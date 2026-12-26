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
from .tracker import IDLE, require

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


def members_of(work: pages.Workspace) -> dict[str, Counter]:
    """Count the issues of each project by status."""
    members = defaultdict(Counter)
    for row in work.rows:
        state = work.status[row["key"]]["state"]
        # Finished tasks fill the ring, but the words never call the issue delivered.
        ended = state == "next" and row["total"] and row["done"] == row["total"]
        members[row["project"]]["tasks_done" if ended else state] += 1
    return members


def rings(work: pages.Workspace) -> dict:
    """List the projects that need a look first, then those with work in progress."""
    members = members_of(work)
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


def lanes(work: pages.Workspace, pieces: dict, calls: list[dict], only: str = "") -> dict:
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
            if not only or only in who.values():
                now_on.setdefault(
                    owner(who), who["actor"] if who["user"] and who["user"] != who["actor"] else ""
                )
    rows = []
    for name, blocks in found.items():
        if only and name != only:
            # An assistant works for somebody, so its work stands in that person's row.
            blocks = [block for block in blocks if block["actor"] == only]
            if not blocks:
                continue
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


def changes_asked(pull: dict) -> bool:
    return pull["status"] == "changes" or "changes_since" in pull


def stage(pull: dict, since: float) -> str | None:
    """Place one pull request. A merged one counts only when it merged in the chosen period."""
    if pull["status"] == "merged":
        return "merged" if (pull["merged_at"] or 0) >= since else None
    if pull["status"] == "closed":
        return None
    return (
        pull["status"] if pull["status"] in ("draft", "approved") and not changes_asked(pull) else "review"
    )


def pulls(work: pages.Workspace, since: float) -> list[dict]:
    """Count pull requests by stage."""
    found = Counter()
    asked = 0
    for row in work.rows:
        for pull in row["prs"]:
            if place := stage(pull, since):
                found[place] += 1
                asked += place == "review" and changes_asked(pull)
    return [
        dict(stage=stage, label=label, count=found[stage], asked=asked if stage == "review" else 0)
        for stage, label in STAGES.items()
    ]


def entries(work: pages.Workspace, done: dict, since: float, *, going: bool = True) -> list[dict]:
    """List what happened on each issue, newest first: what it is doing now, then what it finished."""
    found = []
    for row in work.rows:
        now = work.status[row["key"]]
        fields = dict(key=row["key"], title=row["title"])
        current = None
        if going and now["state"] in ("needs_you", "stuck", "working", "waiting") and now["at"] >= since:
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


BLOCK = dict(done="done", active="going", failed="held", waiting="asked")


def strip(tasks: list[dict], now: float) -> list[list[str]]:
    """Draw one block for each task as (kind, name). Many tasks share the blocks, and then have no names."""
    kinds = []
    for task in tasks:
        quiet = task["status"] == "active" and now - task["since"] > IDLE
        kinds.append("quiet" if quiet else BLOCK.get(task["status"], "rest"))
    if len(kinds) <= MARKS:
        return [[kind, task["name"]] for kind, task in zip(kinds, tasks, strict=True)]
    counts = Counter(kinds)
    return [
        [kind, ""]
        for kind in ("done", "going", "held", "asked", "quiet", "rest")
        if counts[kind]
        for _ in range(max(1, counts[kind] * MARKS // len(kinds)))
    ]


def strips(store, work: pages.Workspace, groups: list[dict], cache, only: dict | None = None) -> None:
    """Add the blocks and the owner to every issue row that a page sends. Only names the tasks to count."""
    owners = {row["key"]: row["users"] for row in work.rows}
    for group in groups:
        for row in group["rows"]:
            tasks = cache.tasks(store, row["key"], work.revisions[row["key"]])
            if only is not None:
                tasks = [task for task in tasks if task["id"] in only[row["key"]]]
                row.update(total=len(tasks), done=sum(task["status"] == "done" for task in tasks))
            row["blocks"] = strip(tasks, work.now)
            who = row["who"][0] if row["who"] else dict(user="", actor="")
            row["owner"] = who["user"] or (owners[row["key"]] or [who["actor"]])[0]


def faces(work: pages.Workspace, names: set[str]) -> dict[str, list[str]]:
    """Give each person one mark for each issue they are on."""
    found = defaultdict(Counter)
    for row in work.rows:
        on = {
            *row["users"],
            *(item["actor"] for item in (*row["running"], *row["sessions"], *row["requests"])),
        }
        for name in on & names:
            found[name][work.status[row["key"]]["state"]] += 1
    return {name: marks(states) for name, states in found.items()}


def recent(store, work: pages.Workspace, cache, since: float) -> dict[str, list[dict]]:
    """Replay the issues that changed since then or in the last hours, and return what they finished."""
    start = min(since, work.now - live_board.SHIFT)
    return cache.finished(
        store, {row["key"]: work.revisions[row["key"]] for row in work.rows if row["updated"] >= start}
    )


def shift(store, work: pages.Workspace, cache, only: str = "") -> dict:
    """Show who was on what in the last hours, for everybody or for one person."""
    keys = {row["key"]: row for row in work.rows}
    calls = tool_calls(store.db, keys, work.now - live_board.SHIFT, work.now)
    return lanes(work, cache.pieces(), calls, only)


def projects_page(work: pages.Workspace, data: dict) -> None:
    """Add a ring to each project that the page sends."""
    members = members_of(work)
    for group in data["groups"]:
        for row in group["rows"]:
            row.update(marks=marks(members[row["name"]]), say=say(members[row["name"]]))


def people_page(store, work: pages.Workspace, data: dict, cache) -> None:
    """Add everybody's last hours, and a ring to each person that the page sends."""
    rows = [row for group in data["groups"] for row in group["rows"]]
    found = faces(work, {row["name"] for row in rows})
    for row in rows:
        row["marks"] = found.get(row["name"], [])
    recent(store, work, cache, work.now)
    data["pictures"] = dict(people=shift(store, work, cache))


def project_page(store, work: pages.Workspace, data: dict, report: dict, cache) -> None:
    """Add a project's questions, its feed and its people. The report has already read its history."""
    since = report["period"]["since"]
    data["pictures"] = dict(
        needs_you=report["now"]["needs_you"],
        stuck=stuck(work),
        feed=feed(work, cache.items(), since),
        people=shift(store, work, cache),
        pulls=pulls(work, since),
    )
    strips(store, work, data["groups"], cache)


DRILLS = ("person", "pulls", "finished", "milestone")


def moment(value: str, now: float) -> float:
    """Read a Unix time from an address."""
    require(value.isascii() and value.isdigit() and len(value) <= 11, "Invalid time.")
    require(now - int(value) <= (live_board.MAX_DAYS + 1) * DAY, "Choose a more recent time.")
    return float(value)


def drill(store, work: pages.Workspace, params: dict, priorities: dict, unread, cache) -> dict:
    """Answer the page behind one person, one stage, one bar or one milestone."""
    kind, now = params["view"], work.now
    period = live_board.period(params.get("since", "overnight"), now)
    since, only, extra = period["since"], None, {}
    if kind == "finished":
        since = moment(params.get("from", ""), now)
        until = moment(params["to"], now) if params.get("to") else now + 1
        done = {
            key: [item for item in items if item["kind"] == "task" and since <= item["at"] < until]
            for key, items in recent(store, work, cache, since).items()
        }
        keys = {key for key, items in done.items() if items}
        extra = dict(
            count=sum(map(len, done.values())), since=since, until=until if params.get("to") else None
        )
    elif kind == "milestone":
        plan = cache.milestones(store, params.get("project", ""), now)["milestones"]
        goal = next((goal for goal in plan if goal["id"] == params.get("milestone")), None)
        require(goal, "Unknown milestone.")
        only = defaultdict(set)
        for task in goal["tasks"]:
            only[task["feature"]].add(task["task"])
        keys = set(only)
        extra = {
            name: goal[name]
            for name in ("id", "name", "goal", "done", "total", "left", "percent", "blocked")
        }
    elif kind == "pulls":
        place = params.get("stage", "")
        require(place in STAGES, "Unknown stage.")
        found = {
            row["key"]: [pull for pull in row["prs"] if stage(pull, since) == place] for row in work.rows
        }
        keys = {key for key, rows in found.items() if rows}
        extra = dict(stage=place, label=STAGES[place], count=sum(map(len, found.values())))
    else:
        name = params.get("name", "")
        require(name, "Nobody has that name.")
        kinds = pages.person_kinds(work)
        items = pages.person_items(work)
        mine = {key for key, _ in items.get(name, {}) if key}
        # Somebody whose work has ended is on nothing now, but their hours and results still lead here.
        done = {
            key: [item for item in found if name in (item["actor"], item["user"])]
            for key, found in recent(store, work, cache, since).items()
        }
        lane = shift(store, work, cache, name)
        keys = mine | {row["key"] for row in work.rows if name in row["users"]}
        keys |= {key for key, found in done.items() if found}
        keys |= {block["key"] for row in lane["rows"] for block in row["blocks"]}
        require(keys or name in kinds or name in items, "Nobody has that name.")
        extra = dict(name=name, kind=kinds.get(name, "assistant"), on=len(mine))
    work = work.only(keys)
    if kind in ("milestone", "pulls"):
        done = recent(store, work, cache, since)
    shown = entries(work, done, since, going=kind != "finished")
    if kind == "person":
        shown = [entry for entry in shown if any(name in who.values() for who in entry["who"])]
    data = dict(
        pages.issue_list(work, params, priorities, unread),
        **extra,
        period=period,
        pictures=dict(feed=dict(entries=shown[:FEED], working=0, more=max(0, len(shown) - FEED))),
    )
    if kind == "person":
        data["pictures"]["people"] = lane
    strips(store, work, data["groups"], cache, only)
    if kind == "pulls":
        for group in data["groups"]:
            for row in group["rows"]:
                row["pulls"] = [pull["ref"] for pull in found[row["key"]]]
    return data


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
