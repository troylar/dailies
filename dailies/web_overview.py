"""Local portfolio and daily briefing projections for the web view."""

import json
from collections import Counter, defaultdict
from datetime import date, datetime
from itertools import islice
from threading import Lock

from . import reports
from .milestones import Project, ProjectScope, day_scope

MAX_ITEMS = 12
SUMMARY_CAPACITY = 12_288
SUMMARY_BUDGET = 8 * 1024 * 1024
MILESTONE_TASK_PAGE = 20
DELTA_FIELDS = ("opening", "added", "removed", "reopened", "finished", "remaining")


def next_items(rows, now):
    """Use the same attention rules as the CLI, showing one reason per issue."""
    seen = set()
    by_key = {row["key"]: row for row in rows}
    for item in reports.attention_items(rows, now):
        key = item["key"]
        if key in seen:
            continue
        seen.add(key)
        yield {**item, "title": by_key[key]["title"]}
    for row in rows:
        if row["key"] not in seen and row["status"] == "paused":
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

    def read(self, store, project, now, source, sequence):
        with self.lock:
            identity = (source, project)
            if self.identity != identity or sequence < self.sequence:
                self.scope = ProjectScope()
                self.identity = identity
            self.sequence = sequence
            return Project(store, project, scope=self.scope).current(now)


def portfolio_data(rows, project, now, milestone_report, task_scope):
    grouped = defaultdict(list)
    for row in rows:
        grouped[row["project"]].append(row)
    result = {
        "projects": [],
        "focus": list(islice(next_items(grouped.get(project, rows), now), MAX_ITEMS)),
    }
    for name, members in sorted(grouped.items(), key=lambda pair: pair[0].casefold()):
        result["projects"].append(
            {
                "name": name,
                "issues": len(members),
                "done": sum(row["done"] for row in members),
                "total": sum(row["total"] for row in members),
                "blocked": sum(row["status"] in ("blocked", "waiting") for row in members),
                "active": sum(row["status"] == "active" for row in members),
                "delivered": sum(row["status"] == "delivered" for row in members),
            }
        )
    if project and project in grouped:
        model = milestone_report()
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
            group["issues"] = list(islice(members.values(), MAX_ITEMS))
            group["scopeChanged"] = bool(group.pop("scope_changes"))
        result["plan"] = {"approved": model["approved"], "groups": groups, "forecast": model["forecast"]}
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


class DailyCache:
    """Retain small per-issue deltas for the current local day."""

    def __init__(self):
        self.lock = Lock()
        self.identity = None
        self.revision = 0
        self.deltas = {}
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
            size = len(body.encode("utf-8"))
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

    def read(self, store, rows, now, source, sequence):
        with self.lock:
            return self._read(store, rows, now, source, sequence)

    def _read(self, store, rows, now, source, sequence):
        day = date.fromtimestamp(now)
        identity = (source, day)
        if self.identity != identity or sequence < self.revision:
            self.identity = identity
            self.revision = 0
            self.deltas.clear()
        midnight = datetime.combine(day, datetime.min.time()).timestamp()
        changed = store.db.execute(
            "SELECT feature,body FROM summaries WHERE revision>? ORDER BY revision", (self.revision,)
        )
        for key, raw in changed:
            summary = json.loads(raw)
            if summary["updated"] < midnight:
                remaining = summary["total"] - summary["done"]
                counts = Counter({field: 0 for field in DELTA_FIELDS})
                counts.update(opening=remaining, remaining=remaining)
                initial = False
            else:
                counts, initial, _ = day_scope(store.read(key), midnight)
            self.deltas[key] = counts, initial
        self.revision = sequence

        totals = Counter({field: 0 for field in DELTA_FIELDS})
        initial_plans = 0
        changes = []
        for row in rows:
            delta, initial = self.deltas[row["key"]]
            totals.update(delta)
            initial_plans += initial
            if row["updated"] >= midnight and len(changes) < MAX_ITEMS:
                changes.append(
                    {
                        "key": row["key"],
                        "title": row["title"],
                        "project": row["project"],
                        "status": row["status"],
                        "updated": row["updated"],
                        "counts": dict(delta),
                    }
                )
        return {
            "day": str(day),
            "at": now,
            "counts": dict(totals),
            "initialPlans": initial_plans,
            "changes": changes,
            "focus": list(islice(next_items(rows, now), MAX_ITEMS)),
        }
