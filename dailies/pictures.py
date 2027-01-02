"""What the pictures on the Now page show: project rings, a feed, people's last hours and pull requests.

The words and every status come from live_board and pages, so a picture cannot disagree with a list.
Everything is counted here and cut to a size that a page can draw. All times are Unix seconds.
Nothing here changes work.
"""

import sqlite3
from bisect import bisect
from collections import Counter, defaultdict
from copy import copy
from datetime import datetime, timedelta

from . import live_board, pages
from .tracker import IDLE, pr_key, require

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
    ("waiting", "waiting"),
    ("working", "working"),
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


def kind_of(work: pages.Workspace, row: dict) -> str:
    """Name an issue's status, apart from work that only awaits its delivery."""
    state = work.status[row["key"]]["state"]
    ended = state == "next" and row["total"] and row["done"] == row["total"]
    return "tasks_done" if ended else state


def members_of(work: pages.Workspace) -> dict[str, Counter]:
    """Count the issues of each project by status."""
    members = defaultdict(Counter)
    for row in work.rows:
        members[row["project"]][kind_of(work, row)] += 1
    return members


def open_rows(work: pages.Workspace) -> list[dict]:
    return [row for row in work.rows if row["status"] not in ("delivered", "paused")]


def reports_of(work: pages.Workspace) -> tuple[Counter, Counter]:
    """Count each project's questions for the viewer and its issues with a failure still open.

    One issue can hold several questions and a failure, but its ring has only one mark.
    """
    questions, failures = Counter(), Counter()
    for row in open_rows(work):
        questions[row["project"]] += sum(
            live_board.is_for(ask["on"], work.viewer) for ask in row["requests"]
        )
        asked = work.status[row["key"]]["state"] == "needs_you"
        failures[row["project"]] += not asked and bool(live_board.trouble(row))
    return questions, failures


def ringed(found: list[dict]) -> dict:
    """Order the project rings and keep as many as fit."""
    order = (*pages.STATES[:-1], "tasks_done", "done")

    def size(row: dict) -> int:
        return sum(count for _, count in row["tally"])

    found = sorted(found, key=lambda row: (order.index(row["state"]), -size(row), row["name"].casefold()))
    return dict(total=len(found), rows=found if len(found) <= RINGS else found[: RINGS - 1])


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
    return ringed(found)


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
    for row in open_rows(work):
        for _, who, *_ in live_board.workers(row, work.tools.get(row["key"], ())):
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
    unknown = 0  # Finished, but sent too late to say in which hour.
    for items in done.values():
        for item in items:
            if item["kind"] == "task" and since <= item["at"] <= now:
                if item.get("untimed"):
                    unknown += 1
                else:
                    counts[bisect(edges, item["at"]) - 1] += 1
    bins = [dict(at=at, count=count) for at, count in zip(edges, counts, strict=True)]
    result = dict(step=step, total=sum(counts) + unknown, bins=bins)
    return result | {"unknown": unknown} if unknown else result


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


def latest_pulls(rows: list[dict]) -> dict[str, dict]:
    """Keep each pull request once, as it was last seen. Several issues can link it."""
    seen = {}
    for row in rows:
        for pull in row["prs"]:
            name = pr_key(pull["ref"])
            if name not in seen or pull["updated"] > seen[name]["updated"]:
                seen[name] = pull
    return seen


def pulls(work: pages.Workspace, since: float) -> list[dict]:
    """Count pull requests by stage, each one once."""
    found = Counter()
    asked = 0
    for pull in latest_pulls(work.rows).values():
        if place := stage(pull, since):
            found[place] += 1
            asked += place == "review" and changes_asked(pull)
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
        # The line takes its time from the newest work whose time is known, and counts the rest apart.
        timed = [item for item in mine if not item.get("untimed")]
        missing = len(mine) - len(timed)
        text = live_board.done_text(counts)
        lines.append(
            dict(
                kind="merged" if counts["merged"] else "done",
                at=(timed or mine)[0]["at"],
                who=[live_board.person(mine[0])],
                done=f"{text}, {missing} at an unknown time" if timed and missing else text,
                **({} if timed else {"untimed": True}),
            )
        )
    return lines


def entries(
    work: pages.Workspace, done: dict, since: float, *, going: bool = True, name: str = ""
) -> list[dict]:
    """Give each issue one entry, newest first: what it is doing now, then what each person finished.

    Every line keeps its own people and time.
    """
    found = []
    for row in work.rows:
        now = work.status[row["key"]]
        lines = finished_lines(done.get(row["key"], ()), since, work.now)
        kind, text = lines[0]["kind"] if lines else "", ""
        # On one person's page, a shared issue says what that person is doing, not only somebody else.
        who = sorted(now["who"], key=lambda one: bool(name) and name not in one.values())
        theirs = not name or any(name in one.values() for one in who)
        busy = now["state"] in ("needs_you", "stuck", "working", "waiting") and now["at"] >= since
        if going and theirs and busy:
            kind, text = now["state"], now["text"]
            team = {"team": True} if now.get("team") else {}
            if now.get("untimed"):
                team["untimed"] = True
            lines.insert(0, dict(kind=kind, at=now["at"], who=who[:2], done="", **team))
        if lines:
            timed = [line for line in lines if not line.get("untimed")]
            found.append(
                dict(
                    key=row["key"],
                    title=row["title"],
                    kind=kind,
                    at=max(line["at"] for line in timed or lines),
                    **({} if timed else {"untimed": True}),
                    text=text,
                    lines=lines[:ACTORS],
                    others=max(0, len(lines) - ACTORS),
                )
            )
    found.sort(key=lambda entry: (-entry["at"], entry["key"]))
    return found


def newest(entry: dict) -> tuple:
    """Order a feed, newest first."""
    return -entry["at"], entry["key"] or ""


def unlinked(work: pages.Workspace, since: float, name: str = "") -> list[dict]:
    """Give the tool calls that no issue claims one entry, with a line for each assistant.

    A name keeps only that assistant's calls.
    """
    latest = {
        call["provider"]: call
        for call in sorted(work.tools.get(None, ()), key=lambda call: call["at"])
        if not name or call["provider"] == name
    }
    calls = sorted((call for call in latest.values() if call["at"] >= since), key=lambda call: -call["at"])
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


def trimmed(found: list[dict], working: int = 0, more: int = 0) -> dict:
    """Keep the newest entries. Work in progress must not push out what finished or got stuck.

    Working and more count the entries that were already left out.
    """
    found = sorted(found, key=newest)
    going = sum(map(only_working, found))
    hidden = going - WORKING if working + going > WORKING + 2 else 0
    hidden = max(0, hidden)
    rest = []
    shown = 0
    for entry in found:
        shown += only_working(entry)
        if not (hidden and only_working(entry) and shown > WORKING):
            rest.append(entry)
    return dict(entries=rest[:FEED], working=working + hidden, more=more + max(0, len(rest) - FEED))


def feed(work: pages.Workspace, done: dict, since: float) -> dict:
    return trimmed(entries(work, done, since) + unlinked(work, since))


def stuck(work: pages.Workspace) -> list[dict]:
    """List failures that are still open, newest first, with the reason ahead of the task."""
    rows = []
    for row in open_rows(work):
        # An issue that needs the viewer is listed once, with its question.
        if work.status[row["key"]]["state"] != "needs_you" and (failure := live_board.trouble(row)):
            text, at, _ = failure
            task, _, reason = live_board.shorten(text).partition(" · ")
            rows.append(
                dict(key=row["key"], title=row["title"], at=at, text=reason or task, task=reason and task)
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
    rows = [row for group in groups for row in group["rows"]]
    with cache.lock:
        cache.sync(store)
        found = {row["key"]: cache.tasks(store, row["key"], work.revisions[row["key"]]) for row in rows}
    for row in rows:
        tasks = found[row["key"]]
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
            found[name][kind_of(work, row)] += 1
    return {name: marks(states) for name, states in found.items()}


def recent(store, work: pages.Workspace, cache, since: float) -> tuple[dict, dict]:
    """Replay the issues that changed since then or in the last hours, or that still have an open wait.

    Return what they finished and when somebody was on them. Another request cannot change either one.
    """
    start = min(since, work.now - live_board.SHIFT)
    revisions = {
        row["key"]: work.revisions[row["key"]]
        for row in work.rows
        if row["updated"] >= start or live_board.unanswered(row)
    }
    with cache.lock:
        cache.sync(store)
        return cache.finished(store, revisions), cache.pieces()


def shift(store, work: pages.Workspace, pieces: dict, only: str = "") -> dict:
    """Show who was on what in the last hours, for everybody or for one person."""
    keys = {row["key"]: row for row in work.rows}
    calls = tool_calls(store.db, keys, work.now - live_board.SHIFT, work.now)
    return lanes(work, pieces, calls, only)


def projects_page(work: pages.Workspace, data: dict) -> None:
    """Add a ring to each project that the page sends."""
    members = members_of(work)
    questions, _ = reports_of(work)
    for group in data["groups"]:
        for row in group["rows"]:
            name = row["name"]
            row.update(marks=marks(members[name]), say=say(members[name], questions[name]))


def people_page(store, work: pages.Workspace, data: dict, cache) -> None:
    """Add everybody's last hours, and a ring to each person that the page sends."""
    rows = [row for group in data["groups"] for row in group["rows"]]
    found = faces(work, {row["name"] for row in rows})
    for row in rows:
        row["marks"] = found.get(row["name"], [])
    _, pieces = recent(store, work, cache, work.now)
    data["pictures"] = dict(people=shift(store, work, pieces))


def project_page(store, work: pages.Workspace, data: dict, report: dict, cache, kept: dict) -> None:
    """Add a project's questions, its feed and its people, from the histories that its report kept."""
    since = report["period"]["since"]
    data["pictures"] = dict(
        needs_you=report["now"]["needs_you"],
        stuck=stuck(work),
        # Every question and failure, including those that the lists above leave out.
        total=report["now"]["counts"]["needs_you"] + report["now"]["counts"]["stuck"],
        feed=feed(work, kept["done"], since),
        people=shift(store, work, kept["pieces"]),
        pulls=pulls(work, since),
    )
    strips(store, work, data["groups"], cache)


DRILLS = ("person", "pulls", "finished", "milestone")


def earlier(task) -> list[dict]:
    """List who worked on a task before whoever has it now, in order, each once."""
    names = dict.fromkeys(task.held)
    names.pop((task.actor, task.user), None)
    return [dict(actor=actor, user=user) for actor, user in names]


def placed(pull: dict) -> dict:
    """Add where one pull request stands, by the same rule as the chart of every stage."""
    place = stage(pull, 0) or "closed"
    return dict(pull, place=place, asked=place == "review" and changes_asked(pull))


def milestone_status(row: dict, tasks: list[dict], viewer: str, now: float) -> dict:
    """Say what a milestone's own tasks are doing on one issue. Other tasks of the issue do not count."""
    chosen = {task["id"] for task in tasks}
    asks = [
        ask for ask in row["requests"] if ask["task"] in chosen and live_board.is_for(ask["on"], viewer)
    ]
    if asks:
        first = min(asks, key=lambda ask: ask["start"])
        text = live_board.shorten(first["reason"])
        return dict(state="needs_you", at=first["start"], who=[live_board.person(first)], text=text)
    going = [task for task in tasks if task["status"] == "active" and now - task["since"] <= IDLE]
    failed = [task for task in tasks if task["status"] == "failed"]
    waiting = [task for task in tasks if task["status"] == "waiting"]
    for state, found in (("stuck", failed), ("waiting", waiting), ("working", going)):
        if found:
            latest = max(found, key=lambda task: task["since"])
            people = [] if state == "waiting" else [live_board.person(task) for task in found]
            return dict(state=state, at=latest["since"], who=people, text=latest["name"])
    return dict(state="next", at=0, who=[], text="")


def milestone_feed(store, work: pages.Workspace, only: dict, cache) -> tuple[pages.Workspace, dict]:
    """Return the statuses and the finished tasks that a milestone's feed may tell."""
    told = copy(work)
    told.status, done = {}, {}
    with cache.lock:
        cache.sync(store)
        found = {
            row["key"]: cache.tasks(store, row["key"], work.revisions[row["key"]]) for row in work.rows
        }
    for row in work.rows:
        key = row["key"]
        tasks = [task for task in found[key] if task["id"] in only[key]]
        told.status[key] = milestone_status(row, tasks, work.viewer, work.now)
        finished = [task for task in tasks if task["status"] == "done"]
        done[key] = [
            dict(kind="task", at=task["since"], actor=task["actor"], user=task["user"])
            for task in sorted(finished, key=lambda task: -task["since"])
        ]
    return told, done


def moment(value: str, now: float) -> float:
    """Read a Unix time from an address."""
    require(value.isascii() and value.isdigit() and len(value) <= 11, "Invalid time.")
    require(now - int(value) <= (live_board.MAX_DAYS + 1) * DAY, "Choose a more recent time.")
    return float(value)


def drill(store, work: pages.Workspace, params: dict, priorities: dict, unread, cache) -> dict:
    """Answer the page behind one person, one stage, one bar or one milestone."""
    kind, now, name = params["view"], work.now, params.get("name", "")
    period = live_board.period(params.get("since", "overnight"), now)
    since, only, extra = period["since"], None, {}
    if kind == "finished":
        since = moment(params.get("from", ""), now)
        until = moment(params["to"], now) if params.get("to") else now + 1
        done = {
            key: [item for item in items if item["kind"] == "task" and since <= item["at"] < until]
            for key, items in recent(store, work, cache, since)[0].items()
        }
        keys = {key for key, items in done.items() if items}
        extra = dict(
            count=sum(map(len, done.values())), since=since, until=until if params.get("to") else None
        )
    elif kind == "milestone":
        with cache.lock:
            cache.sync(store)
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
        # An issue can hold an older sight of a pull request, so each one goes where its newest sight is.
        there = {key for key, pull in latest_pulls(work.rows).items() if stage(pull, since) == place}
        found = {
            row["key"]: [pull for pull in row["prs"] if pr_key(pull["ref"]) in there] for row in work.rows
        }
        keys = {key for key, rows in found.items() if rows}
        extra = dict(stage=place, label=STAGES[place], count=len(there))
    else:
        require(name, "Nobody has that name.")
        kinds = pages.person_kinds(work)
        items = pages.person_items(work)
        mine = {key for key in items.get(name, {}) if key}
        # Somebody whose work has ended is on nothing now, but their hours and results still lead here.
        finished, pieces = recent(store, work, cache, since)
        done = {
            key: [item for item in found if name in (item["actor"], item["user"])]
            for key, found in finished.items()
        }
        lane = shift(store, work, pieces, name)
        keys = mine | {row["key"] for row in work.rows if name in row["users"]}
        keys |= {key for key, found in done.items() if found}
        keys |= {block["key"] for row in lane["rows"] for block in row["blocks"]}
        require(keys or name in kinds or name in items, "Nobody has that name.")
        extra = dict(name=name, kind=kinds.get(name, "assistant"), on=len(mine))
    work = work.only(keys)
    told = work
    if kind == "milestone":
        told, done = milestone_feed(store, work, only, cache)
    elif kind == "pulls":
        done, _ = recent(store, work, cache, since)
    shown = entries(told, done, since, going=kind != "finished", name=name if kind == "person" else "")
    if kind == "person":
        shown = sorted(shown + unlinked(work, since, name), key=newest)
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
