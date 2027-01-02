"""What was done, what is happening now and what is next, across every project.

The terminal, JSON and the Now page all read this one projection. All times are Unix seconds.
It reads what was reported and never changes work.
"""

import json
import re
import sqlite3
from collections import Counter
from datetime import datetime, timedelta
from hashlib import sha256
from threading import Lock

from . import live_tools, projects, reports, roadmap, sources, status_updates
from .milestones import Project, ProjectScope
from .tracker import IDLE, Error, pr_key, require, step_expiry, web_url

SCHEMA = "dailies.now.v1"
EVENING = 18  # The local hour an evening starts, for "Since 6 PM yesterday".
MAX_DAYS = 31
SHIFT = 5 * 3600  # Seconds that the picture of who is on what goes back.
TOOL_QUIET = 10 * 60  # Seconds. A tool call older than this no longer proves that somebody is working.
DUE_SOON = 14  # Calendar days.
DONE_ISSUES = 20
DONE_ITEMS = 5
NOW_ITEMS = 30
EVERY_ITEMS = 2000  # The most questions sent when a page asks for all of them.
NEXT_ISSUES = 12
MILESTONES = 20
TEXT = 160
UNDELIVERED = "All tasks finished, delivery not recorded"
UNLINKED = "Work not linked to an issue"
RANGES = {
    "5h": "in the last 5 hours",
    "overnight": "since 6 PM yesterday",
    "today": "today",
    "7d": "in the last 7 days",
}
# What each state means is fixed here, so the page and the terminal cannot disagree.
STATES = ("stuck", "waiting", "working", "quiet")
LABELS = dict(needs_you="Needs you", stuck="Stuck", working="Working", waiting="Waiting", quiet="Quiet")
TOOLS = {
    "Tests": "Running tests",
    "Edit": "Editing files",
    "Build": "Building",
    "Commit": "Committing",
    "Delegate": "Directing other assistants",
    "Shell": "Running commands",
    "Pull request": "Working on a pull request",
}
COUNTED = dict(task="tasks", commit="commits", merged="merged", stage="stages", moved="moved")
PULLS = {
    "review": "waiting for review",
    "changes": "has requested changes",
    "approved": "approved, not merged yet",
}


def period(value: str, now: float) -> dict:
    """Resolve a named period or an ISO 8601 time in the local time zone."""
    moment = datetime.fromtimestamp(now)
    midnight = moment.replace(hour=0, minute=0, second=0, microsecond=0)
    if value in RANGES:
        # Calendar arithmetic keeps the wall clock right when daylight saving time changes.
        since = {
            "5h": now - 5 * 3600,
            "overnight": (midnight - timedelta(days=1)).replace(hour=EVENING).timestamp(),
            "today": midnight.timestamp(),
            "7d": now - 7 * 86400,
        }[value]
        return dict(id=value, since=since, label=RANGES[value])
    try:
        since = datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
    except (ValueError, OverflowError, OSError):
        since = None
    require(
        since is not None,
        "Choose " + ", ".join(RANGES) + " or an ISO 8601 time such as 2026-01-15T18:00.",
    )
    require(since <= now, "Choose a time in the past.")
    require(now - since <= MAX_DAYS * 86400, f"Choose a time within the last {MAX_DAYS} days.")
    return dict(id="custom", since=since, label="since " + clock(since, now))


def clock(at: float, now: float) -> str:
    """Say a local time briefly, adding the day when it is not today."""
    moment = datetime.fromtimestamp(at)
    text = moment.strftime("%I:%M %p").lstrip("0")
    return (
        text if moment.date() == datetime.fromtimestamp(now).date() else f"{moment:%b} {moment.day}, {text}"
    )


class Viewer(str):
    """Somebody reading a shared project. A wait that names nobody who may answer is for all of them.

    People holds the emails of everyone who may answer there. Named and keys collect, while a page is
    built, whom its open waits name and which issues it holds.
    """

    people: frozenset[str]

    def __new__(cls, email: str, people: frozenset[str]):
        self = super().__new__(cls, email)
        self.people, self.named, self.keys = people, set(), set()
        return self


def for_team(on: str, viewer: str) -> bool:
    """Tell whether a wait names somebody, but nobody who may answer it."""
    return isinstance(viewer, Viewer) and bool(on) and on.casefold() not in viewer.people


def is_for(on: str, viewer: str) -> bool:
    """Tell whether this viewer is asked. Nobody guesses who a name means."""
    return bool(on) and (on.casefold() == viewer.casefold() or for_team(on, viewer))


def shorten(text: str) -> str:
    return text if len(text) <= TEXT else text[: TEXT - 1].rstrip() + "…"


def plural(count: int, noun: str) -> str:
    return f"{count} {noun}" + ("" if count == 1 else "s")


def pull_name(ref: str) -> str:
    """Prefer the number people say aloud. Keep other references whole."""
    match = re.fullmatch(r".+/.+#([0-9]+)", pr_key(ref))
    return f"Pull request #{match[1]}" if match else f"Pull request {ref}"


def finished(feature) -> list[dict]:
    """List what one issue finished, newest first. Reopened tasks and replaced commits are left out."""
    rows = []

    def add(kind, at, text, actor, user="", url=None):
        rows.append(dict(kind=kind, at=at, text=shorten(text), actor=actor or "", user=user or "", url=url))

    for task in feature.leaves():
        if task.status == "done":
            add("task", task.since, task.name, task.actor, task.user)
            if not task.timed:
                rows[-1]["untimed"] = True
    for commit in status_updates.commits(feature.events):
        repository = commit["repository"]
        url = (
            f"https://{repository}/commit/{commit['commit']}"
            if repository.startswith("github.com/")
            else None
        )
        at = status_updates.seconds(commit["happened_at"])
        add(
            "commit",
            at,
            commit["subject"] or f"Commit {commit['commit'][:7]}",
            commit["actor"],
            commit["user"],
            url,
        )
    for pull in feature.prs.values():
        if pull["merged_at"] is not None and pull["status"] == "merged":
            name = pull_name(pull["ref"])
            text = f"{name}, {pull['title']}" if pull["title"] else name
            add("merged", pull["merged_at"], text, pull["actor"], pull["user"], web_url(pull["ref"]))
    for stage in feature.delivery.stages:
        if stage["end"] is not None:
            add("stage", stage["end"], stage["name"], stage["actor"], stage["user"])
    for event in feature.events:
        if event["kind"] == "record" and event.get("topic") == status_updates.TOPIC:
            update = event["payload"]
            if update["kind"] == "status":
                source, _, name = sources.item(update["data"]["link"])
                text = f"{sources.NAMES[source]} {name} moved to {update['data']['status']}"
                at = status_updates.seconds(update["happened_at"])
                link = web_url(update["data"]["link"], issue=True)
                add("moved", at, text, update["actor"], event.get("user"), link)
    return sorted(rows, key=lambda row: row["at"], reverse=True)


def pieces(feature) -> list[dict]:
    """List when somebody worked on an issue, was blocked or asked for something.

    A piece without an end is still going. It counts until its last allowance runs out, when it has one.
    """
    rows = []

    def add(kind, text, start, end, item, until=None):
        rows.append(
            dict(
                kind=kind,
                text=shorten(text),
                start=start,
                end=end,
                until=until,
                actor=item["actor"] or "",
                user=item.get("user") or "",
            )
        )

    for task in feature.leaves():
        who = dict(actor=task.actor, user=task.user)
        for (start, end), (actor, user) in zip(task.spans, task.held, strict=True):
            add("worked", task.name, start, end, dict(actor=actor, user=user))
        for wait in task.waits:
            if not wait.get("untimed"):
                add("waiting", task.name, wait["start"], wait["end"], wait)
        if not task.timed:
            continue  # Its time is when the change arrived, so it draws nothing.
        if task.status == "active":
            add("working", task.name, task.since, None, who, task.since + IDLE)
        elif task.status == "failed" or (task.status == "done" and not task.spans):
            # A result can arrive without a start, so it marks only its own moment.
            add("failed" if task.status == "failed" else "worked", task.name, task.since, task.since, who)
    for flow in feature.flows.values():
        for attempt in filter(None, [*flow.attempts, flow.current]):
            failed = attempt.get("outcome") == "failed"
            for start, end in attempt["pieces"]:
                add("failed" if failed else "worked", attempt["name"], start, end, attempt)
            if attempt is flow.current and attempt["start"] is not None:
                add("working", attempt["name"], attempt["start"], None, attempt, step_expiry(attempt))
    return rows


class BoardCache:
    """Reuse replayed histories between refreshes. Holds no database connection."""

    def __init__(self):
        self.lock = Lock()
        self.source = None
        self.sequence = 0
        self.done = {}
        self.leaves = {}
        self.scopes = {}
        self.dayed = {}

    def reset(self, source: str, sequence: int) -> None:
        """Forget everything after a restore, when event numbers can repeat."""
        if self.source != source or sequence < self.sequence:
            self.done, self.leaves, self.scopes, self.dayed = {}, {}, {}, {}
        self.source, self.sequence = source, sequence

    def sync(self, store) -> None:
        """Drop what a replaced or restored database left here. Call it under the lock, before reading."""
        [source] = store.db.execute("SELECT value FROM metadata WHERE key='source'").fetchone()
        self.reset(source, store.latest_sequence())

    def finished(self, store, revisions: dict[str, int]) -> dict[str, list[dict]]:
        """Read only issues that changed, and keep only those still in the chosen period."""
        from . import day  # It reads the constants of this module.

        previous = self.done

        def replay(key, revision):
            feature = store.read(key)
            # Today's lanes come from the same events, so one read serves both.
            self.dayed[key] = revision, day.facts(feature)
            return revision, finished(feature), pieces(feature)

        self.done = {
            key: previous[key]
            if key in previous and previous[key][0] == revision
            else replay(key, revision)
            for key, revision in revisions.items()
        }
        return self.items()

    def days(self, store, revisions: dict[str, int], replay) -> dict:
        """Return what replay makes of each issue, reading only those that changed."""
        with self.lock:
            self.sync(store)
            found = {}
            for key, revision in revisions.items():
                held = self.dayed.get(key)
                if not held or held[0] != revision:
                    held = revision, replay(store.read(key))
                found[key] = held
            # A page of one project must not forget what another page read.
            self.dayed.update(found)
            return {key: value for key, (_, value) in found.items()}

    def items(self) -> dict[str, list[dict]]:
        """Return what each kept issue finished."""
        return {key: rows for key, (_, rows, _) in self.done.items()}

    def pieces(self) -> dict[str, list[dict]]:
        """Return when somebody was on each kept issue."""
        return {key: rows for key, (_, _, rows) in self.done.items()}

    def tasks(self, store, key: str, revision: int) -> list[dict]:
        """Return the tasks of one issue, read again only after it changed."""
        if self.leaves.get(key, (None,))[0] != revision:
            leaves = [
                dict(
                    id=task.id,
                    name=shorten(task.name),
                    status=task.status,
                    since=task.since,
                    actor=task.actor or "",
                    user=task.user or "",
                )
                for task in store.read(key).leaves()
            ]
            self.leaves[key] = revision, leaves
        return self.leaves[key][1]

    def milestones(self, store, project: str, now: float) -> dict:
        scope = self.scopes.setdefault(project, ProjectScope())
        return Project(store, project, scope=scope).current(now)


def closed(row) -> bool:
    """A delivered or paused issue asks nobody for anything."""
    return row["status"] in ("delivered", "paused")


def unanswered(row) -> bool:
    """Tell whether an open issue has a wait that is still running."""
    if closed(row):
        return False
    return bool(row["requests"]) or any(kind == "waiting" for kind, _, _ in row["signals"])


def done_section(store, rows, revisions, since, now, cache) -> dict:
    """Group finished work by issue. Counts cover the whole period, even when rows are left out."""
    # A report can arrive after the work, but never before it. An issue untouched since then has none.
    # The picture of who is on what covers its own hours, even when the chosen period is shorter,
    # and a wait that is still open reaches into them however old it is.
    horizon = min(since, now - SHIFT)
    changed = {row["key"]: row for row in rows if row["updated"] >= horizon or unanswered(row)}
    found = cache.finished(store, {key: revisions[key] for key in changed})
    totals = Counter(tasks=0, commits=0, merged=0, stages=0, moved=0)
    issues = []
    for key, items in found.items():
        recent = [item for item in items if since <= item["at"] <= now]
        if not recent:
            continue
        counts = Counter(COUNTED[item["kind"]] for item in recent)
        totals.update(counts)
        issues.append(
            dict(
                key=key,
                title=changed[key]["title"],
                project=changed[key]["project"],
                at=recent[0]["at"],
                **({"untimed": True} if recent[0].get("untimed") else {}),
                delivered=changed[key]["status"] == "delivered",
                counts=dict(counts),
                text=done_text(counts),
                items=recent[:DONE_ITEMS],
                more=max(0, len(recent) - DONE_ITEMS),
            )
        )
    issues.sort(key=lambda row: (-row["at"], row["key"]))
    return dict(counts=dict(totals), total=len(issues), issues=issues[:DONE_ISSUES])


def done_text(counts) -> str:
    """Say what happened to one issue in a few words."""
    parts = []
    if counts["tasks"]:
        parts.append(plural(counts["tasks"], "task") + " finished")
    if counts["merged"]:
        parts.append(plural(counts["merged"], "pull request") + " merged")
    if counts["stages"]:
        parts.append(plural(counts["stages"], "delivery step") + " confirmed")
    if counts["commits"]:
        parts.append(plural(counts["commits"], "commit"))
    if counts["moved"]:
        parts.append(plural(counts["moved"], "status change"))
    return ", ".join(parts)


def person(row) -> dict:
    return dict(actor=row["actor"], user=row.get("user", ""))


def same_person(provider: str, known: list[str]) -> dict:
    """Name an assistant once when it reports as "Claude" and is observed as "Claude Code"."""
    name = provider.casefold()
    actor = next((actor for actor in known if name.startswith(actor.casefold())), provider)
    return dict(actor=actor, user="")


def signals(row) -> list[tuple[str, str, float, bool]]:
    """Give each signal with whether its time is only when the change arrived."""
    late = set(row.get("untimed_signals", ()))
    return [(*signal, index in late) for index, signal in enumerate(row["signals"])]


def workers(row, tools) -> list[tuple[float, dict, str, bool]]:
    """List who is on an issue now as (last heard, person, what, time unknown), newest first."""
    found = [
        (item["expires"] - IDLE, person(item), item["name"], item.get("untimed", False))
        for item in row["running"]
    ]
    found += [
        (step["last"], person(step), step["name"], False) for step in row["steps"] if not step["stale"]
    ]
    known = [who["actor"] for _, who, *_ in found]
    known += [item["actor"] for item in row["sessions"] if item["status"] == "running"]
    found += [(tool["at"], same_person(tool["provider"], known), tool["text"], False) for tool in tools]
    named = {who["actor"] for _, who, *_ in found}
    # An open session alone says who is here, not what they are doing.
    found += [
        (item["last"], person(item), "Session open", False)
        for item in row["sessions"]
        if item["status"] == "running" and item["actor"] not in named
    ]
    return sorted(found, key=lambda item: -item[0])


def recent_tools(db: sqlite3.Connection, project: str, now: float) -> dict[str | None, list[dict]]:
    """Group the newest tool call of each assistant session by issue. None holds unlinked work."""
    if live_tools.revision(db) is None:
        return {}
    found = {}
    latest = {}  # When each session started its newest call, and whether that call has no issue.
    # The usual feed keeps the newest 100 calls of all projects, so a busy one would hide the others.
    calls = live_tools.recent(db, now, now - IDLE, project, "", finished_since=now - TOOL_QUIET, size=-1)
    for row in calls:
        running = row["outcome"] == "running"
        at = now if running else row["finished"] or row["started"]
        # An uncertain call ran across a pause, so it does not prove work on this issue.
        if at < now - TOOL_QUIET or row["outcome"] in ("stale", "uncertain"):
            continue
        entry = dict(provider=row["provider"], at=at, text=TOOLS.get(row["name"], f"Using {row['name']}"))
        # Compare starts, because a call that is still running would always look newest.
        latest[row["scope"]] = max(latest.get(row["scope"], (0, False)), (row["started"], not row["issue"]))
        known = found.setdefault(row["issue"], {})
        if row["scope"] not in known or known[row["scope"]]["at"] < at:
            known[row["scope"]] = entry
    # A session often links its branch after its first calls. Count it only where it went next.
    if loose := found.get(None):
        found[None] = {scope: call for scope, call in loose.items() if latest[scope][1]}
    return {key: list(calls.values()) for key, calls in found.items()}


def trouble(row) -> tuple[str, float, bool] | None:
    """Return the newest failure that is still open."""
    failed = [
        (since, text, late) for kind, text, since, late in signals(row) if kind in ("failed", "stopped")
    ]
    if not failed:
        return None
    since, text, late = max(failed)
    return re.sub(r"^#\d+ ", "", text), since, late


def waiting(row, viewer: str) -> tuple[str, float, bool] | None:
    """Return what an issue waits for when that is not the viewer."""
    found = [
        (ask["start"], f"Waiting for {ask['on']}: {ask['reason']}", ask.get("untimed", False))
        for ask in row["requests"]
        if not is_for(ask["on"], viewer)
    ]
    asked = {ask["start"] for ask in row["requests"]}
    found += [
        (since, re.sub(r"^#\d+ ", "", text), late)
        for kind, text, since, late in signals(row)
        if kind == "waiting" and since not in asked
    ]
    delivery = row["delivery"]
    if delivery["waiting"]:
        found.append(
            (delivery["waiting"]["at"], f"{delivery['next']}: {delivery['waiting']['reason']}", False)
        )
    found += [
        (item["last"], f"Ready to pick up: {item['reason']}", False)
        for item in row["sessions"]
        if item["status"] == "handoff"
    ]
    for pull in row["prs"]:
        status = "changes" if "changes_since" in pull and pull["status"] != "closed" else pull["status"]
        if status in PULLS:
            since = pull.get("changes_since", pull["transitions"][-1][0])
            found.append((since, f"{pull_name(pull['ref'])} {PULLS[status]}", False))
    if not found:
        return None
    since, text, late = max(found)
    return text, since, late


def silent(row, running) -> tuple[str, float, list[dict], bool] | None:
    """Return started work that stopped reporting, with the last time anything was heard."""
    # Expired tasks are dropped from the current row, so take the person from the stored summary.
    people = [(item["name"], person(item)) for item in running]
    found = []
    for reason, since, late in [
        (text, since, late) for kind, text, since, late in signals(row) if kind == "active"
    ]:
        name = re.sub(r"^#\d+ ", "", reason)
        # The reason can end with a detail after the task's name.
        who = next((who for task, who in people if name == task or name.startswith(task + " · ")), None)
        found.append((since, name, who, late))
    found += [(step["last"], step["name"], person(step), False) for step in row["steps"]]
    found += [
        (item["last"], "Session open", person(item), False)
        for item in row["sessions"]
        if item["status"] == "stale"
    ]
    if not found:
        return None
    since, text, who, late = max(found, key=lambda item: item[0])
    return text, since, [who] if who else [], late


def standing(row, running, tools, viewer) -> tuple[str, str, float, list[dict], bool] | None:
    """Give one open issue its state, what is happening, since when, who and whether that time is unknown.

    None means nobody is on it.

    Every page reads this, so no two pages can disagree. Running holds the stored tasks, before
    expired ones were dropped.
    """
    active = workers(row, tools)
    who = list({who["actor"]: who for _, who, *_ in reversed(active)}.values())[::-1]
    if failure := trouble(row):
        text, since, late = failure
        return "stuck", text, since, who, late
    if blocked := waiting(row, viewer):
        text, since, late = blocked
        return "waiting", text, since, [], late
    if active:
        return "working", active[0][2], active[0][0], who, active[0][3]
    if quiet := silent(row, running):
        return ("quiet", *quiet)
    return None


def now_section(rows, originals, tools, viewer, every: bool = False) -> tuple[dict, set]:
    """Give each open issue one state, and return every issue that has one.

    Requests for the viewer are listed separately, first.
    """
    needs, items = [], []

    def entry(row, state, text, at, who, untimed=False):
        return dict(
            state=state,
            label=LABELS[state],
            key=row["key"],
            title=row["title"],
            project=row["project"],
            text=shorten(text),
            at=at,
            who=who,
            **({"untimed": True} if untimed else {}),
        )

    for row in rows:
        if closed(row):
            continue
        for ask in row["requests"]:
            if is_for(ask["on"], viewer):
                team = dict(team=True, on=ask["on"]) if for_team(ask["on"], viewer) else {}
                needs.append(
                    dict(
                        entry(
                            row,
                            "needs_you",
                            ask["reason"],
                            ask["start"],
                            [person(ask)],
                            ask.get("untimed", False),
                        ),
                        **team,
                        task=ask["task"],
                        task_name=ask["name"],
                        question=ask["reason"],
                    )
                )
        if any(is_for(ask["on"], viewer) for ask in row["requests"]):
            continue
        if found := standing(row, originals[row["key"]]["running"], tools.get(row["key"], ()), viewer):
            items.append(entry(row, *found))
    for tool in tools.get(None, ()):
        items.append(
            dict(
                state="working",
                label=LABELS["working"],
                key=None,
                title=UNLINKED,
                project=None,
                text=tool["text"],
                at=tool["at"],
                who=[dict(actor=tool["provider"], user="")],
            )
        )
    counts = Counter(item["state"] for item in items)
    needs.sort(key=lambda item: (item["at"], item["key"]))
    items.sort(key=lambda item: (STATES.index(item["state"]), -item["at"], item["key"] or ""))
    found = dict(
        counts=dict(needs_you=len(needs), **{state: counts[state] for state in STATES}),
        needs_you=needs[: EVERY_ITEMS if every else NOW_ITEMS],
        items=items[:NOW_ITEMS],
    )
    if every:
        found["every"] = True
    return found, {item["key"] for item in needs + items}


def next_step(row) -> str:
    """Say what remains without implying that finished tasks were delivered."""
    status = row["status"]
    if status == "paused":
        return "Paused"
    if row.get("answers"):
        return "Answered, ready to resume"
    if status == "delivery pending":
        return f"Confirm {row['delivery']['next']}"
    if status == "tasks done":
        return UNDELIVERED
    if not row["total"]:
        return "No tasks yet"
    return plural(row["left"], "task") + " left" if row["left"] else "Workflow steps left"


def next_order(row: dict, soon: str) -> tuple:
    """Order open issues nobody is on: due soon first, then by priority and rank."""
    return (
        row["due"] is None or row["due"] > soon,
        row["due"] or "",
        row["text"] in ("Paused", UNDELIVERED),
        row["priority"] or "P9",
        row["rank"] or 10**10,
        -row["updated"],
        row["key"],
    )


def next_section(store, rows, busy, project, now, cache) -> dict:
    """List milestones, then open issues nobody is on, with the nearest due date first."""
    today = datetime.fromtimestamp(now).date()
    soon = str(today + timedelta(days=DUE_SOON))
    issues = []
    opened = [row for row in rows if row["status"] != "delivered"]
    for row in opened:
        plan = roadmap.public(row.get("roadmap", {}))
        due = plan.get("due")
        if row["key"] in busy and not (due and due <= soon):
            continue
        issues.append(
            dict(
                key=row["key"],
                title=row["title"],
                project=row["project"],
                text=next_step(row),
                due=due,
                overdue=bool(due) and due < str(today),
                rank=plan.get("rank"),
                priority=plan.get("priority"),
                updated=reports.last_change(row),
            )
        )
    issues.sort(key=lambda row: next_order(row, soon))
    planned = [
        name
        for (name,) in store.db.execute(
            "SELECT DISTINCT project FROM milestone_plans WHERE approved IS NOT NULL ORDER BY project"
        )
        if name in ({project} if project else {row["project"] for row in rows})
    ]
    milestones, unplanned = [], []
    for name in planned:
        report = cache.milestones(store, name, now)
        for goal in report["milestones"]:
            fields = {k: goal[k] for k in ("id", "name", "done", "total", "left", "percent", "blocked")}
            milestones.append(dict(fields, project=name, due=None, changed=bool(goal["scope_changes"])))
        if left := report["unassigned"]["left"]:
            unplanned.append(dict(project=name, tasks=left))
    # Finished milestones stay visible, after the ones that still need work.
    milestones.sort(key=lambda goal: goal["total"] > 0 and not goal["left"])
    done, total = (sum(goal[field] for goal in milestones) for field in ("done", "total"))
    # A plan with removed or split tasks has no percentage, so neither does a sum that includes it.
    review = any(goal["changed"] for goal in milestones)
    return dict(
        milestones=milestones[:MILESTONES],
        milestones_total=len(milestones),
        done=done,
        total=total,
        percent=100 * done // total if total and not review else None,
        review=review,
        unplanned=unplanned,
        issues=issues[:NEXT_ISSUES],
        issues_total=len(issues),
        open=len(opened),
    )


def unmatched(db: sqlite3.Connection, project: str, since: float) -> int:
    """Count commits that reached a project in this period but fit no issue."""
    if not (status_updates.available(db) and projects.available(db)):
        return 0
    return db.execute(
        """SELECT count(*) FROM received_updates r JOIN project_registry p ON p.id=r.project
           WHERE r.seq IS NULL AND r.received>=? AND (?='' OR p.name=?)
           AND json_extract(r.body,'$.kind')='commit'""",
        (since, project, project),
    ).fetchone()[0]


def gaps(db: sqlite3.Connection, names: list[str], project: str, since: float, now: float) -> list[dict]:
    """Say what this report could not know, so silence never looks like nothing happened."""
    found = []
    for name in [project] if project else names:
        for source, check in sources.checks(db, name, now).items():
            if check["state"] != "current":
                text = f"{sources.NAMES[source]} for {name}: {sources.checked_text(check, now)}"
                found.append(dict(kind="source", project=name, text=shorten(text)))
    if count := unmatched(db, project, since):
        text = plural(count, "commit") + (" does" if count == 1 else " do") + " not match an issue"
        found.append(dict(kind="unmatched", project=project or None, text=text))
    return found


def headline(done: dict, current: dict) -> str:
    """Answer the first question in one line."""
    counts = done["counts"]
    first = next(
        (
            text
            for number, text in (
                (counts["tasks"], plural(counts["tasks"], "task") + " finished"),
                (counts["merged"], plural(counts["merged"], "pull request") + " merged"),
                (counts["stages"], plural(counts["stages"], "delivery step") + " confirmed"),
                (counts["commits"], plural(counts["commits"], "commit") + " made"),
            )
            if number
        ),
        "Nothing reported finished",
    )
    working = current["counts"]["working"]
    return f"{first}, {working or 'none'} in progress"


def read(
    store,
    viewer: str,
    now: float,
    *,
    since: str = "overnight",
    project: str = "",
    loaded=None,
    cache=None,
    kept: dict | None = None,
    every: bool = False,
) -> dict:
    """Build the whole report inside the caller's read transaction. Loaded holds rows and revisions.

    Kept receives the histories that the report was built from. Another request can change the cache later.
    """
    chosen = period(since, now)
    cache = cache or BoardCache()
    rows, revisions = loaded or ({}, {})
    if loaded is None:
        store.refresh(rows, revisions=revisions)
    names = sorted({row["project"] for row in rows.values()}, key=lambda name: (name.casefold(), name))
    require(not project or project in names, "No issues in this project. Check dailies project list.")
    current = reports.choose(rows, False, now, preserve_order=True)
    if project:
        current = [row for row in current if row["project"] == project]
    with cache.lock:
        cache.sync(store)
        done = done_section(store, current, revisions, chosen["since"], now, cache)
        happening, busy = now_section(current, rows, recent_tools(store.db, project, now), viewer, every)
        upcoming = next_section(store, current, busy, project, now, cache)
        if kept is not None:
            kept.update(done=cache.items(), pieces=cache.pieces())
    missing = gaps(store.db, names, project, chosen["since"], now)
    return dict(
        schema=SCHEMA,
        at=now,
        viewer=viewer,
        project=project or None,
        projects=names,
        # Unlinked activity and unmatched commits can arrive before the first issue.
        empty=not (names or happening["items"] or missing),
        period=chosen,
        headline=headline(done, happening),
        done=done,
        now=happening,
        next=upcoming,
        gaps=missing,
    )


def revision(db: sqlite3.Connection, now: float) -> list:
    """Change whenever the report could, without building it."""
    received = (
        db.execute("SELECT count(*),max(received) FROM received_updates WHERE seq IS NULL").fetchone()
        if status_updates.available(db)
        else None
    )
    return [
        db.execute(
            "SELECT value,(SELECT coalesce(max(seq),0) FROM events) FROM metadata WHERE key='source'"
        ).fetchone(),
        db.execute("SELECT count(*),max(approved) FROM milestone_plans").fetchone(),
        live_tools.revision(db),
        sources.revision(db),
        received,
        int(now // 30),
    ]


def page(
    store, params: dict, viewer: str, now: float, etag: str | None, daily, cache, chosen=None
) -> tuple:
    """Answer one request from the Now page, or 304 when nothing changed."""
    from . import day, pages, pictures  # These read the statuses of the list pages, which read this module.

    since, project = params.get("since", "overnight"), params.get("project", "")
    state = [
        revision(store.db, now),
        since,
        project,
        viewer,
        chosen,
        params.get("who"),
        params.get("lanes"),
    ]
    tag = '"' + sha256(json.dumps(state).encode()).hexdigest() + '"'
    if tag == etag:
        return 304, tag, None
    if daily:
        loaded = daily.summaries(store, ())
    else:
        rows, revisions = {}, {}
        store.refresh(rows, revisions=revisions)
        loaded = rows, revisions
    if isinstance(viewer, Viewer):
        viewer.keys.update(loaded[0])
        viewer.named.update(
            ask["on"].casefold() for row in loaded[0].values() for ask in row.get("requests", ())
        )
    kept: dict = {}
    try:
        report = read(
            store,
            viewer,
            now,
            since=since,
            project=project,
            loaded=loaded,
            cache=cache,
            kept=kept,
            every=params.get("who") == "every",
        )
        if not report["empty"]:
            report["pictures"] = pictures.board(store, viewer, report, loaded, kept)
            work = pages.Workspace(store, viewer, now, project=report["project"] or "", loaded=loaded)
            report["day"] = day.read(store, work, cache or BoardCache(), params)
    except Error as exc:
        return 400, "", dict(error=str(exc))
    return 200, tag, report


def arguments(sub, clean) -> None:
    label = "Show what was done, what is happening now and what is next"
    parser = sub.add_parser("now", help=label, description=label)
    parser.add_argument("--project", type=clean)
    parser.add_argument(
        "--since",
        default="overnight",
        type=clean,
        metavar="PERIOD",
        help="5h, overnight (6 PM yesterday), today, 7d or an ISO 8601 time (default: overnight)",
    )
    parser.add_argument("--user", type=clean, help="whose requests to show under Needs you")
    parser.add_argument("--json", action="store_true")


def command(store, viewer: str, opts: dict, as_json: bool) -> None:
    store.db.execute("BEGIN")
    report = read(store, viewer, store.clock(), since=opts["since"], project=opts["project"] or "")
    print(json.dumps(report, ensure_ascii=False) if as_json else "\n".join(lines(report)))


def names(who: list[dict]) -> str:
    return ", ".join(dict.fromkeys(item["actor"] for item in who if item["actor"]))


def lines(report: dict) -> list[str]:
    """Write the report for a terminal, in the order the page shows it."""
    now = report["at"]
    if report["empty"]:
        return ["Nothing here yet.", 'Start with dailies plan KEY "What you want to do" --project NAME.']
    result = [f"{report['project'] or 'All projects'} · {report['headline']}"]
    happening, done, upcoming = report["now"], report["done"], report["next"]

    def section(title, rows, empty):
        result.append(title)
        result.extend(f"  {row}" for row in rows or [empty])

    def current(item):
        # The section title already says that these need the viewer.
        label = None if item["state"] == "needs_you" else item["label"]
        parts = [label, item["key"], item["title"], names(item["who"]), item["text"]]
        age = sources.age(now - item["at"])
        return " · ".join([*filter(None, parts), f"last heard {age}" if item.get("untimed") else age])

    if happening["needs_you"]:
        section("Needs you", map(current, happening["needs_you"]), "")
    finished_rows = [
        f"{row['project']} · {row['key']} · {row['title']} · {row['text']} · {clock(row['at'], now)}"
        for row in done["issues"]
    ]
    if done["total"] > len(done["issues"]):
        finished_rows.append(f"{done['total'] - len(done['issues'])} more issues")
    section(f"Done {report['period']['label']}", finished_rows, "Nothing was reported as finished.")
    section("Now", list(map(current, happening["items"])), "Nobody has reported work in progress.")
    goals = [
        f"{goal['project']} · {goal['name']} · {progress(goal)} · {goal['due'] or 'No date set'}"
        for goal in upcoming["milestones"]
    ]
    goals += [
        f"{row['project']} · {plural(row['tasks'], 'open task')} not in a milestone"
        for row in upcoming["unplanned"]
    ]
    issues = [
        " · ".join(filter(None, [row["key"], row["title"], row["text"], due_text(row)]))
        for row in upcoming["issues"]
    ]
    section("Next", goals + issues, "No open work.")
    result.append(f"{plural(upcoming['open'], 'open issue')} in total")
    if report["gaps"]:
        section("Could be missing", [gap["text"] for gap in report["gaps"]], "")
    return result


def progress(goal: dict) -> str:
    if not goal["total"]:
        return "No tasks"
    share = "Plan needs review" if goal["percent"] is None else f"{goal['percent']}%"
    return f"{share}, {goal['done']} of {goal['total']} tasks"


def due_text(row: dict) -> str:
    return row["due"] and ("Overdue, was due " if row["overdue"] else "Due ") + row["due"]
