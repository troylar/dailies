"""Today's work, one lane for each person and assistant on each issue, drawn from event times.

A bar is solid only as far as something was heard. Where nothing was heard for longer than the allowance,
and where an end was worked out rather than reported, the segment is a "gap", which the page fades. Waiting
is its own kind and never counts as work. The capped spans that effort totals use are not used here.

All times are Unix seconds. Nothing here changes work or stores anything.
"""

from collections import defaultdict
from datetime import datetime
from itertools import pairwise

from . import live_board, pages, status_updates
from .live_board import TOOL_QUIET, shorten
from .tracker import IDLE, happened, require, scoped_eta, task_history

LANES = 50  # Lanes sent before the page offers more.
MOST = 2000  # The most lanes one request can ask for.
ASKS = 30  # Questions for the viewer that are sent. The count always says how many there are.
SAID = 4  # Lines of what happened behind one lane.
TAIL = 15 * 60  # Seconds. The longest a fade runs past the last word on work that is still open.
AGO = 3 * 3600  # Seconds. The least a day shows behind now.
ORDER = ("needs", "stuck", "working", "waiting", "quiet", "done")
# Now folds from the bottom, so what is cut for length is the least urgent.
NOW_ORDER = ("needs", "stuck", "waiting", "working", "quiet", "done")
# "every" shows everyone, and asks for every question rather than the oldest ones.
FILTERS = ("", "needs", "quiet", "agents", "every")


def midnight(now: float) -> float:
    return datetime.fromtimestamp(now).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()


def lane() -> dict:
    return dict(work=[], waits=[], marks=[], signs=[], said=[])


def facts(feature) -> dict:
    """Replay one issue into lanes keyed by (user, actor). Nothing here depends on the time of reading."""
    lanes = defaultdict(lane)
    open_tasks: dict[int, tuple[tuple, dict]] = {}
    open_waits: dict[int, dict] = {}
    steps: dict[str, tuple[tuple, dict]] = {}
    held: list[tuple[tuple, dict]] = []
    held_steps: dict[str, tuple[tuple, dict]] = {}

    late = False  # Whether the change being replayed was sent too late to time.

    def say(who, at, text):
        lanes[who]["said"].append((at, shorten(text), late))

    def begin(who, at, name, **more):
        piece = dict(start=at, end=None, name=name, signs=[], own=False, failed=False, **more)
        if late:
            piece["untimed"] = True
        lanes[who]["work"].append(piece)
        return piece

    def close(who, piece, at, by):
        # Somebody else's report ends the work, but says nothing about how long it went on.
        piece.update(end=at, own=who == by)
        if late or at < piece["start"]:
            piece["untimed"] = True

    for event in feature.events:
        kind, when = event["kind"], happened(event)
        late = when is None
        # With no known time, the arrival only keeps the change in its place. It is never shown or drawn.
        at = event["at"] if late else when
        who = (event.get("user") or "", event.get("actor") or "")
        if who[1] and not late:
            lanes[who]["signs"].append(at)
        if "state" in event and event.get("id") is not None:
            number, state = event["id"], event["state"]
            task = feature.tasks[number]
            if number in open_tasks:
                owner, piece = open_tasks.pop(number)
                close(owner, piece, at, who)
                if state == "failed":
                    piece.update(failed=True, detail=shorten(event.get("detail") or ""))
            if number in open_waits:
                ended = open_waits.pop(number)
                ended["end"] = at
                if late or at < ended["start"]:
                    ended["untimed"] = True
            if state == "active":
                open_tasks[number] = who, begin(who, at, task.name, task=number)
                say(who, at, f"Started {task.name}")
            elif state == "waiting":
                wait = dict(
                    start=event.get("happened_at", at),  # The same start that an answer names.
                    end=None,
                    on=event.get("on") or "",
                    reason=shorten(event.get("detail") or ""),
                    task=number,
                    name=task.name,
                    **({"untimed": True} if late else {}),
                )
                lanes[who]["waits"].append(wait)
                open_waits[number] = wait
                say(who, at, "Stopped to ask " + (wait["on"] or "for something"))
            elif state == "done":
                say(who, at, f"Finished {task.name}")
            elif state == "failed":
                say(who, at, f"Failed {task.name}")
        elif kind == "suspend":
            held = list(open_tasks.items())
            for _, (owner, piece) in held:
                close(owner, piece, at, who)
            open_tasks = {}
            held_steps, steps = steps, {}
            for owner, piece in held_steps.values():
                close(owner, piece, at, who)
        elif kind == "resume":
            for number, (owner, piece) in held:
                open_tasks[number] = owner, begin(owner, at, piece["name"], task=number)
            held = []
            for name, (owner, piece) in held_steps.items():
                again = begin(owner, at, piece["name"], step=True, allowance=piece["allowance"])
                steps[name] = owner, again
            held_steps = {}
        elif kind == "begin":
            allowance = event.get("idle_seconds", IDLE)
            steps[event["lane"]] = who, begin(who, at, event["name"], step=True, allowance=allowance)
            say(who, at, f"Started {event['name']}")
        elif kind == "pulse" and event.get("lane") in steps:
            steps[event["lane"]][1]["signs"].append(at)
        elif kind == "end" and event.get("lane") in steps:
            owner, piece = steps.pop(event["lane"])
            close(owner, piece, at, who)
            if event.get("outcome") == "failed":
                piece.update(failed=True, detail=shorten(event.get("detail") or ""))
                say(owner, at, f"{piece['name']} failed")
        elif kind == "record" and event.get("topic") == status_updates.TOPIC:
            update = event["payload"]
            if update["kind"] == "commit":
                committed = status_updates.seconds(update["happened_at"])
                lanes[who]["signs"].append(committed)
                lanes[who]["marks"].append((committed, "commit", "Commit"))
                say(
                    who,
                    committed,
                    "Commit: " + (update["data"].get("subject") or update["data"]["commit"][:7]),
                )
        elif kind == "pr":
            name = live_board.pull_name(event["ref"])
            merged = event.get("status") == "merged"
            label = name + (" merged" if merged else "") + ", reported"
            lanes[who]["marks"].append((at, "merged" if merged else "pr", label))
            say(who, at, f"{name}{' merged' if merged else ''}, when Dailies was told")
    return dict(
        lanes=dict(lanes),
        tasks=feature.tasks,
        history=task_history(feature.leaves()),
        paused=feature.paused,
    )


def segments(piece: dict, signs: list, now: float) -> tuple[list, bool]:
    """Cut one piece of work into what was heard and what was not. Say whether it goes on now."""
    start, end = piece["start"], piece["end"]
    allowance = piece.get("allowance", IDLE)
    if piece.get("tool"):
        return [[start, end if end is not None else now, "work"]], end is None
    found = {start, *(at for at in (*signs, *piece["signs"]) if start < at < (now if end is None else end))}
    if end is not None and piece["own"]:
        found.add(end)
    points = sorted(found)
    cut = [[a, b, "work" if b - a <= allowance else "gap"] for a, b in pairwise(points)]
    last = points[-1]
    if end is not None:
        if not piece["own"] and end > last:
            cut.append([last, end, "gap"])
        return cut, False
    # A timed command checks in by itself, so it is still running until its allowance runs out.
    live = now - last <= TOOL_QUIET or (
        piece.get("step", False) and allowance < IDLE and now <= last + allowance
    )
    if live:
        # Heard of just now, so this stretch is what is going on now.
        cut = [[a, b, "now" if kind == "work" else kind] for a, b, kind in cut]
        cut.append([last, now, "now"])
    else:
        cut.append([last, last + min(TAIL, (now - last) * 0.7), "gap"])
    return cut, live


def joined(cut: list) -> list:
    """Draw touching segments of one kind as one."""
    found: list = []
    for start, end, kind in sorted(cut):
        if found and found[-1][2] == kind and kind != "gap" and start <= found[-1][1] + 1:
            found[-1][1] = max(found[-1][1], end)
        else:
            found.append([start, end, kind])
    return found


def heard(piece: dict, signs: list) -> float:
    """When anything was last heard of one piece of work."""
    end = piece["end"]
    found = [at for at in (*signs, *piece["signs"]) if at >= piece["start"] and (end is None or at <= end)]
    return max([piece["start"], *found, *([end] if end is not None and piece["own"] else [])])


def estimate(found: dict, piece: dict, now: float) -> list | None:
    """Time ahead as a range from this issue's own finished tasks, or nothing."""
    task = found["tasks"].get(piece.get("task"))
    if task is None:
        return None
    _, rest = scoped_eta([task], now, found["history"])
    if not rest or rest[2] <= 0:
        return None
    return [rest[0], rest[2]]


def draw(found: dict, who: tuple, mine: dict, viewer: str, now: float) -> dict | None:
    """Say where one lane stands now, and cut its bars. None when it has nothing to show today."""
    day = midnight(now)
    bars, live, going, failed = [], [], [], None
    for piece in mine["work"]:
        if found["paused"] and piece["end"] is None:
            continue
        cut, on = segments(piece, mine["signs"], now)
        if not piece.get("untimed"):  # A bar would show hours that nobody knows.
            bars += [part for part in cut if part[1] >= day]
        if on:
            live.append(piece)
        if piece["end"] is None:
            going.append(piece)
        if piece["failed"]:
            failed = piece
        elif failed and piece["start"] >= failed["end"]:
            failed = None
    open_waits = [wait for wait in mine["waits"] if wait["end"] is None]
    asked = [wait for wait in open_waits if live_board.is_for(wait["on"], viewer)]
    for wait in mine["waits"]:
        end = wait["end"] if wait["end"] is not None else now
        if end >= day and not wait.get("untimed"):
            bars.append([wait["start"], end, "ask" if wait["end"] is None and wait in asked else "wait"])
    marks = [mark for mark in mine["marks"] if day <= mark[0] <= now]
    gaps = any(
        item.get("untimed") and (item["end"] is None or item["end"] >= day)
        for item in (*mine["work"], *mine["waits"])
    )
    if not (bars or marks or going or open_waits or gaps):
        return None
    user, actor = who
    last = max(
        [
            day,
            *(heard(piece, mine["signs"]) for piece in mine["work"]),
            *(mark[0] for mark in mine["marks"]),
        ]
    )
    row = dict(actor=actor or user, user=user, heard=last, eta=None, ask=None, failed=False)
    if asked:
        wait = min(asked, key=lambda item: item["start"])
        row["untimed"] = bool(wait.get("untimed"))
        row.update(state="needs", text=wait["reason"], at=wait["start"])
        row["ask"] = dict(task=wait["task"], name=wait["name"], at=wait["start"], question=wait["reason"])
        if live_board.for_team(wait["on"], viewer):
            row["ask"].update(team=True, on=wait["on"])
    elif live:
        piece = max(live, key=lambda item: item["start"])
        row["untimed"] = bool(piece.get("untimed"))
        eta = None if row["untimed"] else estimate(found, piece, now)
        row.update(state="working", text=piece["name"], at=piece["start"], eta=eta)
    elif failed and not any(piece["start"] >= failed["end"] for piece in mine["work"]):
        text = failed.get("detail") or f"{failed['name']} failed"
        row["untimed"] = bool(failed.get("untimed"))
        row.update(state="stuck", text=text, at=failed["end"], failed=True)
    elif open_waits:
        wait = max(open_waits, key=lambda item: item["start"])
        row["untimed"] = bool(wait.get("untimed"))
        row.update(state="waiting", text=wait["reason"] or wait["name"], at=wait["start"], on=wait["on"])
    elif going:
        piece = max(going, key=lambda item: item["start"])
        row.update(state="quiet", text=f"Was on {piece['name']}", at=heard(piece, mine["signs"]))
        row["heard"] = row["at"]
    else:
        closed = [piece for piece in mine["work"] if piece["end"] is not None]
        merged = [mark for mark in marks if mark[1] == "merged"]
        if closed:
            piece = max(closed, key=lambda item: item["end"])
            row["untimed"] = bool(piece.get("untimed"))
            done = piece["name"] in (text.removeprefix("Finished ") for _, text, _ in mine["said"])
            row.update(
                state="done", text=("Finished " if done else "Was on ") + piece["name"], at=piece["end"]
            )
        elif marks:
            mark = (merged or marks)[-1]
            row.update(state="done", text=mark[2], at=mark[0])
        else:
            return None
    row["bars"] = joined(bars)
    row["marks"] = [list(mark) for mark in marks]
    today = [item for item in mine["said"] if item[2] or item[0] >= day]
    said = sorted(today, key=lambda item: item[:2], reverse=True)[:SAID]
    row["said"] = [[None if late else at, text] for at, text, late in said]
    if gaps:
        row["gaps"] = True
    if not row.get("untimed"):
        row.pop("untimed", None)
    return row


def tool_work(calls: list[dict], lanes: dict, now: float) -> None:
    """Add observed tool calls, which are good short spans, to the lanes they belong to."""
    for call in calls:
        mine = lanes[call["key"]].setdefault((call["user"], call["actor"]), lane())
        running = call["end"] >= now
        mine["work"].append(
            dict(
                start=call["start"],
                end=None if running else call["end"],
                name=call["text"],
                signs=[],
                own=True,
                failed=False,
                tool=True,
            )
        )


def share(groups: list[dict], limit: int, now: float) -> list[dict]:
    """Cut Now's groups so that each state has some rows to open, and nothing newly stuck is left out."""
    quota, taken, take = max(1, limit // 4), defaultdict(int), []
    for group in groups:
        state = min((row["state"] for row in group["lanes"]), key=NOW_ORDER.index)
        new = state == "stuck" and max(row["heard"] for row in group["lanes"]) > now - 3600
        take.append(min(quota, len(group["lanes"])) if new or taken[state] < quota else 0)
        taken[state] += take[-1]
    # Room that no state needed goes to the most urgent rows that were cut.
    room = max(0, limit - sum(take))
    for place, group in enumerate(groups):
        more = min(room, len(group["lanes"]) - take[place])
        take[place] += more
        room -= more
    return [
        dict(group, lanes=group["lanes"][:count])
        for group, count in zip(groups, take, strict=True)
        if count
    ]


def limits(params: dict) -> tuple[str, int]:
    """Check who to show and how many lanes."""
    who = params.get("who", "")
    require(who in FILTERS, "Unknown filter.")
    limit = params.get("lanes", str(LANES))
    require(limit.isascii() and limit.isdigit() and len(limit) <= 5, "Invalid page.")
    return who, min(MOST, max(LANES, int(limit)))


def read(store, work: pages.Workspace, cache, params: dict) -> dict:
    """Page through today's lanes, those that need the viewer first and the rest by issue.

    Only issues with work today, an open wait or open work are replayed, and each only when it changed.
    """
    from . import pictures  # It reads the statuses of the list pages, which read this module.

    now, day = work.now, midnight(work.now)
    who, limit = limits(params)
    who = "" if who == "every" else who
    rows = {row["key"]: row for row in work.rows}
    # A tool call leaves no event on its issue, so the issue does not look changed today.
    calls = pictures.tool_calls(store.db, rows, day, now)
    called = {call["key"] for call in calls}
    wanted = {
        key: row
        for key, row in rows.items()
        if row["updated"] >= day
        or key in called
        or live_board.unanswered(row)
        or row["running"]
        or row["steps"]
        or any(item["status"] == "running" for item in row["sessions"])
    }
    found = cache.days(store, {key: work.revisions[key] for key in wanted}, facts)
    lanes = {
        key: {name: dict(mine, work=list(mine["work"])) for name, mine in item["lanes"].items()}
        for key, item in found.items()
    }
    tool_work(calls, lanes, now)
    kinds = pages.person_kinds(work)
    drawn = []
    for key, mine in lanes.items():
        for name, item in mine.items():
            row = draw(found[key], name, item, work.viewer, now)
            if row is None:
                continue
            row["key"] = key
            row["kind"] = kinds.get(
                row["actor"], "assistant" if row["user"] not in ("", row["actor"]) else "person"
            )
            drawn.append(row)
    counts = dict(
        everyone=len(drawn),
        needs=sum(row["state"] == "needs" for row in drawn),
        quiet=sum(row["state"] == "quiet" for row in drawn),
        agents=sum(row["kind"] == "assistant" for row in drawn),
        working=sum(row["state"] == "working" for row in drawn),
    )
    starts = [part[0] for row in drawn for part in row["bars"]] + [
        mark[0] for row in drawn for mark in row["marks"]
    ]
    first = datetime.fromtimestamp(max(day, min(starts, default=now))).replace(
        minute=0, second=0, microsecond=0
    )
    since = max(day, min(first.timestamp(), now - AGO))
    heard_of = [row["heard"] for row in drawn]
    shown = [
        row
        for row in drawn
        if who == ""
        or (who == "needs" and row["state"] == "needs")
        or (who == "quiet" and row["state"] == "quiet")
        or (who == "agents" and row["kind"] == "assistant")
    ]
    # On Now the question itself leads the page, and finished work has its own part.
    going = params.get("view") == "now"
    asks = sorted(
        (row for row in shown if row["state"] == "needs"), key=lambda row: (row["at"], row["key"])
    )
    rest = [row for row in shown if row["state"] != "needs" and not (going and row["state"] == "done")]
    urgency = NOW_ORDER if going else ORDER
    by_issue = defaultdict(list)
    for row in rest:
        by_issue[row["key"]].append(row)
    for mine in by_issue.values():
        mine.sort(key=lambda row: (urgency.index(row["state"]), row["actor"].casefold(), row["actor"]))
    order = sorted(
        by_issue,
        key=lambda key: (
            min(urgency.index(row["state"]) for row in by_issue[key]),
            -max(row["heard"] for row in by_issue[key]),
            key,
        ),
    )
    every = [
        dict(
            key=key,
            title=rows[key]["title"],
            project=rows[key]["project"],
            done=rows[key]["done"],
            total=rows[key]["total"],
            lanes=by_issue[key],
            count=len(by_issue[key]),
        )
        for key in order
    ]
    if going:
        groups = share(every, limit, now)
    else:
        groups, sent = [], 0
        for group in every:
            if sent >= limit:
                break
            groups.append(dict(group, lanes=group["lanes"][: limit - sent]))
            sent += len(groups[-1]["lanes"])
    kept = {group["key"] for group in groups}
    left = [key for key in order if key not in kept]
    hidden = sum(group["count"] - len(group["lanes"]) for group in groups) + sum(
        len(by_issue[key]) for key in left
    )
    # How many lanes there are of each state, sent or not: the count and the oldest last word.
    tally: dict[str, list] = {}
    for row in rest:
        seen = tally.setdefault(row["state"], [0, now])
        seen[0] += 1
        seen[1] = min(seen[1], row["heard"])
    asks = asks[: ASKS if who != "needs" else limit]
    for row in (*asks, *(row for group in groups for row in group["lanes"])):
        row["title"] = rows[row["key"]]["title"]
        row["project"] = rows[row["key"]]["project"]
    return dict(
        since=since,
        until=now,
        who=who,
        counts=counts,
        asks=asks,
        groups=groups,
        tally=[[state, count, oldest] for state, (count, oldest) in tally.items()],
        # Issues with a stuck lane, sent or not, so that no page counts one of them twice.
        failing=sorted({row["key"] for row in rest if row["state"] == "stuck"}),
        more=dict(issues=len(left), lanes=hidden, shown=limit),
        heard=max(heard_of, default=None),
    )
