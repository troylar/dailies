"""The issue, project and people lists of the local dashboard.

Every status comes from live_board.standing, so a list and the Now page cannot disagree. Lists are
grouped and cut here, because a workspace can hold thousands of issues and a browser should not.
All times are Unix seconds. Nothing here changes work.
"""

import json
from collections import Counter, defaultdict
from copy import copy
from hashlib import sha256

from . import live_board, reports, roadmap, seen, web_activity
from .live_board import shorten
from .providers import PROVIDERS
from .tracker import Error, require

LABELS = dict(
    needs_you="Needs you",
    stuck="Stuck",
    waiting="Waiting",
    working="Working",
    quiet="Quiet",
    next="Next up",
    todo="Not started",
    paused="Paused",
    done="Done",
)
STATES = tuple(LABELS)
URGENT = ("needs_you", "stuck", "working")
SHORT = 20  # Up to this many rows, a page shows every open group in full.
FIRST = 10  # Rows of a group before its button.
SPARE = 2  # Rows that are shown rather than hidden behind a button.
MORE = 50  # Rows added by each press of a button.
CALM = 7 * 86400  # Seconds without a change before a project is quiet.
RECENT = 30 * 86400  # Seconds a person stays listed after their last issue changed.
PROJECT_GROUPS = dict(look="Needs a look", moving="Moving", calm="Quiet", done="Done")
PEOPLE_GROUPS = dict(
    needs_you="Needs you", stuck="Has stuck work", working="Working", idle="Nothing running now"
)
KINDS = dict(person="People", assistant="Assistants")
ASSISTANTS = {name.casefold() for key, item in PROVIDERS.items() for name in (key, item.name)}
PERSON_ITEMS = 5


def status(row: dict, running: list, tools, viewer: str) -> dict:
    """Give any issue exactly one status. A request for the viewer comes before everything else."""
    team, late = {}, False
    if row["status"] == "delivered":
        found = "done", "Delivered", row["delivery"]["finished_at"], []
    elif row["status"] == "paused":
        found = "paused", "Paused", reports.last_change(row), []
        late = row.get("last_untimed", False)
    elif asks := [ask for ask in row["requests"] if live_board.is_for(ask["on"], viewer)]:
        first = min(asks, key=lambda ask: ask["start"])
        found = "needs_you", first["reason"], first["start"], [live_board.person(first)]
        late = first.get("untimed", False)
        if live_board.for_team(first["on"], viewer):
            team = dict(team=True)
    elif standing := live_board.standing(row, running, tools, viewer):
        *found, late = standing
    else:
        late = row.get("last_untimed", False)
        found = (
            "next" if row["done"] else "todo",
            live_board.next_step(row),
            reports.last_change(row),
            [],
        )
    state, text, at, who = found
    if late:
        team["untimed"] = True
    return dict(state=state, label=LABELS[state], text=shorten(text), at=at, who=who, **team)


def opened(params: dict) -> dict[str, int]:
    """Read which groups to extend, as "waiting:1,todo:2", where the number counts presses."""
    found = {}
    for part in filter(None, params.get("open", "").split(",")):
        name, _, presses = part.partition(":")
        require(presses.isascii() and presses.isdigit() and len(presses) <= 5, "Invalid group.")
        found[name] = int(presses)
    return found


def cut(name: str, label: str, rows: list, presses: int, *, full: bool, closed: bool) -> dict:
    """Send the first rows of a group, and always its true count."""
    if presses:
        limit = presses * MORE
    elif full:
        limit = SHORT
    else:
        limit = 0 if closed else FIRST
    if len(rows) - limit <= SPARE:
        limit = len(rows)
    return dict(id=name, label=label, count=len(rows), rows=rows[:limit])


def grouped(entries: list, labels: dict, params: dict, *, closed=(), key="state") -> dict:
    """Split rows into groups, urgent first. Counts always cover every row, even when one is chosen."""
    chosen = params.get("state", "")
    require(not chosen or chosen in labels, "Unknown status.")
    groups = defaultdict(list)
    for entry in entries:
        groups[entry[key]].append(entry)
    active = sum(len(rows) for name, rows in groups.items() if name != "done")
    full = active <= SHORT
    presses = opened(params)
    if chosen or len(groups) == 1:
        # Somebody who asked for one group, or has only one, should not have to open it.
        # The browser counts only its own presses, so this one comes on top of them.
        name = chosen or next(iter(groups))
        presses[name] = presses.get(name, 0) + 1
    return dict(
        counts={name: len(groups[name]) for name in labels if groups[name]},
        chosen=chosen or None,
        full=full,
        groups=[
            cut(
                name,
                labels[name],
                groups[name],
                presses.get(name, 0),
                full=full and name != "done",
                closed=name in closed,
            )
            for name in labels
            if groups[name] and chosen in ("", name)
        ],
    )


class Workspace:
    """One reading of every issue, shared by the lists on a page."""

    def __init__(self, store, viewer: str, now: float, daily=None, *, project="", loaded=None):
        if loaded:
            rows, self.revisions = loaded
        elif daily:
            rows, self.revisions = daily.summaries(store, ())
        else:
            rows, self.revisions = {}, {}
            store.refresh(rows, revisions=self.revisions)
        self.loaded = rows, self.revisions
        self.viewer, self.now = viewer, now
        self.tools = live_board.recent_tools(store.db, project, now)
        self.names = sorted({row["project"] for row in rows.values()}, key=lambda n: (n.casefold(), n))
        require(not project or project in self.names, "No issues in this project.")
        chosen = reports.choose(rows, False, now, revisions=self.revisions)
        self.rows = [row for row in chosen if not project or row["project"] == project]
        self.status = {
            row["key"]: status(row, rows[row["key"]]["running"], self.tools.get(row["key"], ()), viewer)
            for row in self.rows
        }

    def only(self, keys: set[str]) -> "Workspace":
        """Keep some of the issues, without reading anything again."""
        found = copy(self)
        found.rows = [row for row in self.rows if row["key"] in keys]
        return found


def issue_rows(work: Workspace, rows: list, priorities: dict, unread) -> list[dict]:
    found = []
    for row in rows:
        plan = roadmap.public(row.get("roadmap", {}))
        found.append(
            dict(
                work.status[row["key"]],
                key=row["key"],
                title=row["title"],
                project=row["project"],
                done=row["done"],
                total=row["total"],
                updated=reports.last_change(row),
                due=plan.get("due"),
                plan=plan or None,
                place=priorities.get(row["key"], "normal"),
                unread=unread(row["key"], row.get("change_seq", work.revisions[row["key"]])),
            )
        )
    return found


def in_order(rows: list[dict], order: str) -> list[dict]:
    """Sort inside a group. The oldest request comes first, because it has waited longest."""
    if order == "oldest":
        rows = rows[::-1]
    elif order == "project":
        rows = sorted(rows, key=lambda row: (row["project"].casefold(), row["project"]))
    elif order in roadmap.SORTS:
        field = roadmap.SORTS[order]

        def planned(row):
            value = (row["plan"] or {}).get(field)
            return value is None, value if value is not None else "", row["key"]

        return sorted(rows, key=planned)
    else:
        require(order == "recent", "Unknown issue order.")
        rows = sorted(rows, key=lambda row: row["at"] if row["state"] == "needs_you" else 0)
    places = dict(pinned=0, normal=1, deprioritized=2)
    return sorted(rows, key=lambda row: places[row["place"]])


def issue_list(work: Workspace, params: dict, priorities: dict, unread) -> dict:
    """List issues by status, with the filters of the Issues page."""
    search = params.get("q", "").casefold().strip()
    rows = [row for row in work.rows if web_activity.matches(row, search)] if search else work.rows
    if statuses := params.get("status"):
        allowed = reports.status_selection(statuses.split(","))
        rows = [row for row in rows if row["status"] in allowed]
    if delivery := params.get("delivery"):
        require(delivery in reports.DELIVERY_FILTERS, "Unknown delivery filter.")
        rows = [row for row in rows if reports.delivery_bucket(row) == delivery]
    entries = in_order(issue_rows(work, rows, priorities, unread), params.get("sort", "recent"))
    closed = [state for state in STATES if state not in URGENT]
    return grouped(entries, LABELS, params, closed=closed)


def names(who: list[dict]) -> str:
    return live_board.names(who) or "Somebody"


def project_line(state: str, rows: list[dict]) -> str:
    """Say in one line what decides a project's status."""
    first = rows[0]
    if state == "needs_you":
        if len(rows) > 1:
            return f"{len(rows)} issues are waiting for your answer"
        return f"{names(first['who'])} is waiting for your answer on {first['title']}"
    more = f", and {len(rows) - 1} more" if len(rows) > 1 else ""
    if state == "working" and first["who"] and not more:
        return f"{names(first['who'])} is working on {first['title']}"
    if state in ("stuck", "waiting") and not more:
        return f"{first['title']}: {first['text']}"
    return first["title"] + more


def project_list(work: Workspace, params: dict) -> dict:
    """Give each project the status of its most urgent issue."""
    search = params.get("q", "").casefold().strip()
    members, matching = defaultdict(list), set()
    for row in work.rows:
        members[row["project"]].append(row)
        if search in " ".join((row["project"], *row["users"])).casefold():
            matching.add(row["project"])
    entries = []
    for name in work.names:
        if name not in matching:
            continue
        rows = members[name]
        found = [dict(work.status[row["key"]], title=row["title"]) for row in rows]
        state = min((item["state"] for item in found), key=STATES.index)
        changed = max(reports.last_change(row) for row in rows)
        if state in ("needs_you", "stuck"):
            group = "look"
        elif state == "done":
            group = "done"
        else:
            group = "moving" if state == "working" or work.now - changed < CALM else "calm"
        entries.append(
            dict(
                group=group,
                state=state,
                label=LABELS[state],
                name=name,
                text=shorten(project_line(state, [item for item in found if item["state"] == state])),
                at=changed,
                done=sum(row["done"] for row in rows),
                total=sum(row["total"] for row in rows),
            )
        )
    entries.sort(key=lambda row: (STATES.index(row["state"]), -row["at"], row["name"]))
    return grouped(entries, PROJECT_GROUPS, params, closed=("calm", "done"), key="group")


def person_kinds(work: Workspace) -> dict[str, str]:
    """Tell assistants from people. An assistant works for somebody, or is one that Dailies knows."""
    kinds, helpers = {}, set()
    for row in work.rows:
        for name in row["users"]:
            kinds[name] = "person"
        for item in (*row["running"], *row["steps"], *row["sessions"], *row["requests"]):
            kinds.setdefault(item["actor"], "person")
            if item["user"] and item["user"] != item["actor"]:
                helpers.add(item["actor"])
    owners = {name for row in work.rows for name in row["users"]}
    for name in kinds:
        if name.casefold() in ASSISTANTS or name in helpers - owners:
            kinds[name] = "assistant"
    return kinds


def person_items(work: Workspace) -> dict[str, dict[tuple, dict]]:
    """Collect what each person and assistant is on, once for each issue and state."""
    found = defaultdict(dict)

    def add(name, row, doing, text, at, state=None):
        """Keep one entry for each issue. It shows the issue's state and remembers what this name does."""
        mine = found[name].get(row["key"])
        if mine and STATES.index(mine["doing"]) <= STATES.index(doing):
            return
        state = state or doing
        entry = dict(state=state, label=LABELS[state], key=row["key"], title=row["title"])
        found[name][row["key"]] = dict(entry, text=shorten(text), at=at, doing=doing)

    unlinked = dict(key=None, title="Work not linked to an issue")
    for tool in work.tools.get(None, ()):
        add(tool["provider"], unlinked, "working", tool["text"], tool["at"])

    for row in work.rows:
        now = work.status[row["key"]]
        if now["state"] in ("done", "paused"):
            continue
        # What outranks working is said of everybody on the issue, as every other page says it.
        over = now["state"] if now["state"] in ("needs_you", "stuck", "waiting") else None
        for ask in row["requests"]:
            if live_board.is_for(ask["on"], work.viewer):
                add(ask["actor"], row, "needs_you", ask["reason"], ask["start"])
        if now["state"] == "stuck":
            # With several contributors and nobody on it, a failure belongs to no one in particular.
            alone = row["users"] if len(row["users"]) == 1 else []
            for name in [who["actor"] for who in now["who"]] or alone:
                add(name, row, "stuck", now["text"], now["at"])
        for at, who, text, _ in live_board.workers(row, work.tools.get(row["key"], ())):
            helped = who["user"] and who["user"] != who["actor"]
            add(who["actor"], row, "working", f"{text}, for {who['user']}" if helped else text, at, over)
            if helped:
                add(who["user"], row, "working", f"{who['actor']}: {text}", at, over)
    return found


def people_list(work: Workspace, params: dict) -> dict:
    """List people and assistants with what they are on, those who need the viewer first."""
    kinds, items = person_kinds(work), person_items(work)
    heard = {}
    for row in work.rows:
        for name in row["users"]:
            heard[name] = max(heard.get(name, 0), reports.last_change(row))
        for session in row["sessions"]:
            heard[session["actor"]] = max(heard.get(session["actor"], 0), session["last"])
    search = params.get("q", "").casefold().strip()
    kind = params.get("kind", "")
    require(not kind or kind in KINDS, "Unknown kind.")
    entries, tally = [], Counter()
    for name in sorted({*heard, *items}, key=lambda name: (name.casefold(), name)):
        mine = sorted(items.get(name, {}).values(), key=lambda i: (STATES.index(i["doing"]), -i["at"]))
        if not mine and work.now - heard[name] > RECENT:
            continue
        said = " ".join((name, *(f"{item['key']} {item['title']}" for item in mine)))
        if search not in said.casefold():
            continue
        # Live tool calls name an assistant that no issue lists.
        what = kinds.get(name, "assistant")
        tally[what] += 1
        entries.append(
            dict(
                name=name,
                kind=what,
                state=mine[0]["doing"] if mine else "idle",
                states=sorted({item["doing"] for item in mine}),
                at=mine[0]["at"] if mine else heard[name],
                items=[{k: v for k, v in item.items() if k != "doing"} for item in mine[:PERSON_ITEMS]],
                total=len(mine),
            )
        )
    entries.sort(key=lambda row: (tuple(PEOPLE_GROUPS).index(row["state"]), -row["at"], row["name"]))
    shown = [row for row in entries if kind in ("", row["kind"])]
    page = grouped(shown, PEOPLE_GROUPS, params)
    if len(shown) <= SHORT:
        # A short list reads better as people, then their assistants.
        chosen = [row for row in shown if page["chosen"] in (None, row["state"])]
        page["groups"] = grouped(chosen, KINDS, {}, key="kind")["groups"]
    return dict(
        page,
        kinds=dict(tally),
        kind=kind or None,
        working=sum("working" in row["states"] for row in entries),
        asking=sum(row["state"] == "needs_you" for row in entries),
    )


def project_page(store, work: Workspace, params: dict, priorities: dict, unread, board) -> dict:
    """Show one project: its issues, what was finished and its milestones."""
    from . import day, pictures  # They read the statuses of this module.

    kept: dict = {}
    report = live_board.read(
        store,
        work.viewer,
        work.now,
        since=params.get("since", "overnight"),
        project=params["project"],
        loaded=work.loaded,
        cache=board,
        kept=kept,
    )
    data = dict(
        issue_list(work, params, priorities, unread),
        name=params["project"],
        period=report["period"],
        finished=report["done"],
        milestones=report["next"]["milestones"],
        milestones_total=report["next"]["milestones_total"],
        unplanned=sum(row["tasks"] for row in report["next"]["unplanned"]),
        gaps=report["gaps"],
        **totals(work),
    )
    pictures.project_page(store, work, data, report, board, kept)
    data["day"] = day.read(store, work, board, params)
    return data


def totals(work: Workspace) -> dict:
    """Count tasks and open issues, for the arcs and the headline."""
    states = Counter(entry["state"] for entry in work.status.values())
    return dict(
        done=sum(row["done"] for row in work.rows),
        total=sum(row["total"] for row in work.rows),
        open=len(work.rows) - states["done"],
        issues=len(work.rows),
        states={state: states[state] for state in STATES if states[state]},
    )


def standing(store, key: str, viewer: str, now: float) -> dict:
    """Say where one issue stands, with the same words as every list."""
    rows = {}
    store.refresh(rows, keys=(key,))
    [row] = reports.choose(rows, False, now)
    tools = live_board.recent_tools(store.db, row["project"], now).get(key, ())
    return status(row, rows[key]["running"], tools, viewer)


MODES = ("issues", "projects", "project", "people", "more", "person", "pulls", "finished", "milestone")


def page(
    store,
    params: dict,
    viewer: str,
    now: float,
    etag: str | None,
    daily,
    board,
    *,
    priorities,
    root,
    chosen,
) -> tuple:
    """Answer one request from a list page, or 304 when nothing changed."""
    from . import pictures  # It reads the statuses of this module.

    marker = seen.version(root) if root else None
    state = [live_board.revision(store.db, now), params, viewer, priorities, marker, chosen]
    tag = '"' + sha256(json.dumps(state, sort_keys=True).encode()).hexdigest() + '"'
    if tag == etag:
        return 304, tag, None
    mode = params["view"]
    board = board or live_board.BoardCache()

    def unread(key, revision):
        return seen.changed(root, key, revision)

    try:
        require(mode != "project" or params.get("project"), "Choose a project.")
        work = Workspace(store, viewer, now, daily, project=params.get("project", ""))
        if mode == "projects":
            data = dict(project_list(work, params), **totals(work))
            pictures.projects_page(work, data)
        elif mode == "project":
            data = project_page(store, work, params, priorities, unread, board)
        elif mode == "people":
            data = people_list(work, params)
            pictures.people_page(store, work, data, board)
        elif mode in pictures.DRILLS:
            data = pictures.drill(store, work, params, priorities, unread, board)
        elif mode == "more":
            data = totals(work)
        else:
            data = dict(issue_list(work, params, priorities, unread), **totals(work))
    except Error as exc:
        return 400, "", dict(error=str(exc))
    waiting = sum(entry["state"] == "needs_you" for entry in work.status.values())
    return 200, tag, dict(data, now=now, viewer=viewer, projects=work.names, waiting=waiting)
