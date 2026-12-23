"""Local portfolio and daily briefing projections for the web view."""

import json
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from itertools import islice
from threading import Lock

from . import reports
from .milestones import Project, ProjectScope, day_scope, issue_memberships, plan_cutoff, roadmap
from .tracker import require

MAX_ITEMS = 12
SUMMARY_CAPACITY = 12_288
SUMMARY_BUDGET = 8 * 1024 * 1024
MILESTONE_TASK_PAGE = 20
BRIEFING_DAYS = (1, 3, 7)
DELTA_FIELDS = ("opening", "added", "removed", "reopened", "finished", "remaining")


def next_items(rows, now, revisions=None):
    """Use the same attention rules as the CLI, showing one reason per issue."""
    seen = set()
    candidates = reports.focus_candidates(rows, now, MAX_ITEMS)
    for item in reports.attention_items(candidates, now, include_title=True):
        key = item["key"]
        if key in seen:
            continue
        seen.add(key)
        yield item
    paused = [row for row in rows if row["status"] == "paused" and row["key"] not in seen]
    if revisions is not None:
        reports.sort_recent(paused, revisions)
    for row in paused:
        yield {
            "key": row["key"],
            "project": row["project"],
            "title": row["title"],
            "kind": "paused",
            "text": "Paused · resume when ready",
            "since": row["updated"],
        }


class MilestoneCache:
    """Reuse the leaf projection for the most recently viewed project."""

    def __init__(self):
        self.lock = Lock()
        self.identity = None
        self.sequence = 0
        self.scope = ProjectScope()

        self.plan_key = None
        self.goals = []
        self.written = None

    def memberships(self, store, feature, source, revision):
        """Read one approved plan and count only current leaves of this issue."""
        identity = (source, feature.project, revision)
        with self.lock:
            if identity != self.plan_key:
                row = store.db.execute(
                    "SELECT plan,base,approved FROM milestone_plans WHERE project=? AND revision=? AND approved IS NOT NULL",
                    (feature.project, revision),
                ).fetchone()
                self.goals = json.loads(row[0])
                self.written = plan_cutoff(store.db, row[1], row[2])
                self.plan_key = identity
            goals, since = self.goals, self.written
        return issue_memberships(feature, goals, since)

    def read(self, store, project, now, source, sequence):
        with self.lock:
            identity = (source, project)
            if self.identity != identity or sequence < self.sequence:
                self.scope = ProjectScope()
                self.identity = identity
            self.sequence = sequence
            return Project(store, project, scope=self.scope).current(now)


def portfolio_data(
    rows,
    project,
    now,
    milestone_report,
    task_scope,
    *,
    revisions=None,
    releases=(),
    delivery_filter=None,
    delivery_page=1,
    remaining=False,
):
    from . import rollup

    grouped = defaultdict(list)
    for row in rows:
        grouped[row["project"]].append(row)
    result = {
        "projects": [],
        "focus": list(islice(next_items(grouped.get(project, rows), now, revisions), MAX_ITEMS)),
    }
    for name, members in sorted(grouped.items(), key=lambda pair: pair[0].casefold()):
        done = total = active = blocked = delivered = without_stages = 0
        for row in members:
            done += row["done"]
            total += row["total"]
            status = row["status"]
            blocked += status in ("blocked", "waiting")
            active += status == "active"
            without_stages += rollup.lacks_stages(row, status)
            delivered += status == "delivered"
        result["projects"].append(
            dict(
                name=name,
                **rollup.delivery_counts(len(members), delivered, without_stages),
                done=done,
                total=total,
                blocked=blocked,
                active=active,
            )
        )
    if project and project in grouped:
        model = milestone_report()
        if releases:
            result["roadmap"] = roadmap(
                model,
                releases,
                delivery_filter=delivery_filter,
                page=delivery_page,
                remaining=remaining,
                titles={row["key"]: row["title"] for row in grouped[project]} if delivery_filter else None,
            )
        groups = model["milestones"]
        if model["unassigned"]["total"] or not groups:
            groups.append(model["unassigned"])
        for group in groups:
            leaves = group.pop("tasks")
            if task_scope and (group["id"] or "unassigned") == task_scope[0]:
                milestone, key, load_tasks = task_scope
                result["taskScope"] = {"milestone": milestone, "issue": key, **load_tasks(leaves)}
            ranks = {"failed": 0, "waiting": 0, "stale": 1, "active": 2}
            members = {}
            for task in leaves:
                key = task["feature"]
                if key not in members:
                    members[key] = {"key": key, "done": 0, "total": 0, "next": None}
                members[key]["total"] += 1
                members[key]["done"] += task["status"] == "done"
                rank = ranks.get(task["status"])
                next_task = members[key]["next"]
                if rank is not None and (next_task is None or rank < next_task["rank"]):
                    members[key]["next"] = {
                        "rank": rank,
                        "name": task["name"],
                        "detail": task["detail"],
                        "owner": task["user"],
                    }
            group["issueCount"] = len(members)
            # Page around the requested issue even when it is outside the first window.
            keys = list(members)
            current = (
                task_scope[1] if task_scope and (group["id"] or "unassigned") == task_scope[0] else None
            )
            start = keys.index(current) // MAX_ITEMS * MAX_ITEMS if current in members else 0
            end = start + MAX_ITEMS
            group["issues"] = [members[k] for k in keys[start:end]]
            if len(keys) > MAX_ITEMS:
                group["window"] = dict(
                    start=start,
                    previous=keys[start - MAX_ITEMS] if start else None,
                    next=keys[end] if end < len(keys) else None,
                )
            group["scopeChanged"] = bool(group.pop("scope_changes"))
        result["plan"] = {
            "approved": model["approved"],
            "groups": groups,
            "unclear": model["unclear"],
            "forecast": model["forecast"],
        }
    return result


def milestone_tasks(store, leaves, key, page, now):
    """Return the requested leaf page and the ancestors that put it in context."""
    assigned = [task for task in leaves if task["feature"] == key]
    total = len(assigned)
    page = min(page, max(0, (total - 1) // MILESTONE_TASK_PAGE))
    if not total:
        return {"total": 0, "page": 0, "pageSize": MILESTONE_TASK_PAGE, "tasks": []}
    feature = store.read(key)
    attached = reports.links(feature)
    start = page * MILESTONE_TASK_PAGE
    nodes = {}
    for leaf in assigned[start : start + MILESTONE_TASK_PAGE]:
        task = feature.tasks[leaf["task"]]
        nodes[task.id] = {
            "id": task.id,
            "parent": task.parent,
            "name": leaf["name"],
            "status": leaf["status"],
            "detail": leaf["detail"],
            "user": leaf["user"],
            "actor": task.actor,
            "children": [],
            "links": list(attached[task.id].values()),
            **reports.task_clock(task, now),
        }
        while task.parent and task.parent not in nodes:
            task = feature.tasks[task.parent]
            nodes[task.id] = {
                "id": task.id,
                "parent": task.parent,
                "name": task.name,
                "children": [],
                "links": list(attached[task.id].values()),
            }
    ordered = [nodes[task_id] for task_id in sorted(nodes)]
    for node in ordered:
        if node["parent"]:
            nodes[node["parent"]]["children"].append(node["id"])
    return {"total": total, "page": page, "pageSize": MILESTONE_TASK_PAGE, "tasks": ordered}


@dataclass
class BriefingWindow:
    revision: int = 0
    changes: dict = field(default_factory=dict)


class DailyCache:
    """Retain small per-issue deltas for the selected local calendar window."""

    def __init__(self):
        self.lock = Lock()
        self.identity = None
        self.windows = {}
        self._summaries = {}

    def summaries(self, store, scope):
        """Reuse exact JSON across snapshots. Concurrent readers build independent indexes."""
        previous = self._summaries
        current = {}
        fields = {}
        remaining = SUMMARY_BUDGET

        def decode(body):
            nonlocal remaining
            if len(current) >= SUMMARY_CAPACITY or len(body) > 4096:
                return json.loads(body)
            size = len(body) if body.isascii() else len(body.encode("utf-8"))
            if size > remaining:
                return json.loads(body)
            remaining -= size
            row = previous.get(body)
            if row is None:
                # Share the repeated top-level field names within this scan.
                # The per-scan pool cannot grow across imports or restores.
                row = {fields.setdefault(k, k): v for k, v in json.loads(body).items()}
            current[body] = row
            return row

        rows = {}
        revisions = {}
        store.refresh(rows, projects=scope, decode=decode, revisions=revisions)
        self._summaries = current
        return rows, revisions

    def read(self, store, rows, now, source, sequence, *, days=1):
        require(days in BRIEFING_DAYS, "Choose a briefing window of 1, 3 or 7 days.")
        with self.lock:
            return self._read(store, rows, now, source, sequence, days)

    def _read(self, store, rows, now, source, sequence, days):
        day = date.fromtimestamp(now)
        start = day - timedelta(days=days - 1)
        identity = (source, day)
        if self.identity != identity:
            self.identity = identity
            self.windows.clear()
        window = self.windows.setdefault(days, BriefingWindow())
        if sequence < window.revision:
            window.changes.clear()
            window.revision = 0
        midnight = datetime.combine(start, datetime.min.time()).timestamp()
        changed = store.db.execute(
            "SELECT feature,body FROM summaries WHERE revision>? ORDER BY revision", (window.revision,)
        )
        for key, raw in changed:
            summary = json.loads(raw)
            if summary.get("change_at", summary["updated"]) >= midnight:
                counts, initial, _ = day_scope(store.read(key), midnight)
                window.changes[key] = counts, initial
            else:
                window.changes.pop(key, None)
        window.revision = sequence

        totals = Counter({field: 0 for field in DELTA_FIELDS})
        initial_plans = 0
        for row in rows:
            recorded = window.changes.get(row["key"])
            if recorded is None:
                remaining = row["total"] - row["done"]
                totals["opening"] += remaining
                totals["remaining"] += remaining
            else:
                delta, initial = recorded
                totals.update(delta)
                initial_plans += initial
        # Both briefing callers pass newest substantive change first, including ties.
        recent = islice((row for row in rows if reports.last_change(row) >= midnight), MAX_ITEMS)
        return {
            "day": str(day),
            "start": str(start),
            "days": days,
            "at": now,
            "counts": dict(totals),
            "initialPlans": initial_plans,
            "changes": [
                {
                    "key": row["key"],
                    "title": row["title"],
                    "project": row["project"],
                    "status": row["status"],
                    "updated": row.get("change_at", row["updated"]),
                    "counts": dict(window.changes[row["key"]][0]),
                }
                for row in recent
            ],
            "focus": list(islice(next_items(rows, now), MAX_ITEMS)),
        }


def add_progress(brief, rows, project, milestone_report):
    """Use the same scope and snapshot for terminal and browser progress."""
    from . import rollup

    brief["overall"] = rollup.progress(rows)
    if project and rows:
        report = milestone_report()
        brief["forecast"] = report["forecast"]
        groups = list(report["milestones"])
        if report["approved"] and report["unassigned"]["total"]:
            groups.append(report["unassigned"])
        fields = (
            "id",
            "name",
            "done",
            "total",
            "percent",
            "blocked",
            "finished_today",
            "added",
            "forecast",
        )
        brief["goals"] = [{k: g[k] for k in fields} for g in groups]


def show_briefing(store, project, days, as_json):
    from . import rollup

    cache = DailyCache()
    store.db.execute("BEGIN")
    rows, revisions = cache.summaries(store, (project,) if project else ())
    now = store.clock()
    chosen = reports.choose(rows, False, now, revisions=revisions)
    result = cache.read(store, chosen, now, None, store.latest_sequence(), days=days)
    add_progress(result, chosen, project, lambda: Project(store, project).current(now))
    if as_json:
        print(json.dumps(result))
        return
    from .display import percent
    from .milestone_view import effort, rate

    counts = result["counts"]
    date_span = result["day"] if days == 1 else f"{result['start']} to {result['day']}"
    print(f"{project or 'All projects'} · {date_span}")
    print(f"{counts['opening']} open at start · {counts['finished']} finished · {counts['remaining']} left")
    print(f"{counts['added']} added · {counts['removed']} removed · {counts['reopened']} reopened")
    overall = result["overall"]
    print(
        f"Tasks · {overall['done']}/{overall['total']} done · {percent(overall['done'], overall['total'])}"
    )
    print(f"Issues · {rollup.delivery_text(overall)} · {overall['unplanned']} without tasks")
    if "forecast" in result:
        print(effort(result["forecast"]))
        for goal in result["goals"]:
            print(f"  {goal['name']} · {goal['done']}/{goal['total']} done · {rate(goal)}")
            print(f"    {goal['blocked']} blocked · {goal['finished_today']} finished today")
            print(f"    {effort(goal['forecast'])}")
    for title, rows in (("Needs attention", result["focus"]), ("Recent work", result["changes"])):
        if rows:
            print(title)
        for row in rows:
            detail = (
                row.get("text")
                or f"{row['counts']['finished']} finished · {row['counts']['remaining']} left"
            )
            print(f"  {row['key']} · {row['title']} · {detail}")
