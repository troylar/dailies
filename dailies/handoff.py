"""Local, replayable plan previews. A pin identifies content, never a permission."""

import hashlib
import json
import re

from . import dependencies, roadmap
from .tracker import Feature, require

PIN = re.compile(r"v1-([1-9][0-9]{0,17})-([0-9]{1,18})-([0-9a-f]{64})")


def project(db, feature, revision):
    assignments = {}
    if revision:
        row = db.execute(
            "SELECT plan FROM milestone_plans WHERE project=? AND revision=? AND approved IS NOT NULL",
            (feature.project, revision),
        ).fetchone()
        require(row, "Approved milestone revision unavailable.")
        for goal in json.loads(row[0]):
            for task in goal["tasks"].get(feature.key, []):
                assignments[task] = goal["id"]
    tasks = [
        dict(
            id=t.id,
            name=t.name,
            parent=t.parent,
            status="group" if t.children else t.status,
            milestone=assignments.get(t.id),
            test=t.test,
        )
        for t in feature.tasks.values()
        if t.status != "dropped"
    ]
    prs = []
    for i, (ref, pr) in enumerate(feature.prs.items(), 1):
        label = ref if re.fullmatch(r"[\w.-]+/[\w.-]+#[0-9]+", ref) else f"PR {i}"
        prs.append(dict(ref=label, status=pr["status"], head=pr.get("head")))
    done, total = feature.counts()
    return dict(
        key=feature.key,
        title=feature.title,
        events=len(feature.events),
        milestone_revision=revision,
        roadmap=roadmap.public(roadmap.current(feature.events)),
        tasks=tasks,
        done=done,
        total=total,
        prs=prs,
        delivery=feature.delivery.summary()["finished"],
    )


def plan_requirements(events):
    """Keep the original pin encoding for issues without task selections."""
    edges = dependencies.current(events)
    bindings = dependencies.bindings(events)
    return [edges, bindings] if bindings else edges


def token(issue_id, doc, edges):
    # Retain prior pins for plans without requirements. Never render the condition text.
    content = [issue_id, doc]
    if edges:
        content.append(edges)
    raw = json.dumps(content, sort_keys=True, separators=(",", ":")).encode()
    return f"v1-{doc['events']}-{doc['milestone_revision']}-{hashlib.sha256(raw).hexdigest()}"


def changes(before, after):
    def leaves(plan):
        return {t["id"]: t for t in plan["tasks"] if t["status"] != "group"}

    old, new = leaves(before), leaves(after)
    return dict(
        added=sorted(new.keys() - old.keys()),
        removed=sorted(old.keys() - new.keys()),
        changed=sorted(k for k in new.keys() & old.keys() if old[k] != new[k]),
        roadmap_changed=before["roadmap"] != after["roadmap"],
        delivery_changed=before["delivery"] != after["delivery"],
        prs_changed=before["prs"] != after["prs"],
        milestone_changed=before["milestone_revision"] != after["milestone_revision"],
    )


def preview(store, key, pin=None):
    """Caller holds one read transaction for both the pinned and latest revisions."""
    return preview_issue(store, store.read(key), pin)


def preview_issue(store, issue: Feature, pin: str | None = None) -> dict:
    """Use one loaded issue for both the plan and its dependency selections."""
    key = issue.key
    require(issue.key, "Unknown issue.")
    identity = {"key": key, "tasks": []}
    store.identify(identity)
    revision = (
        store.db.execute(
            "SELECT max(revision) FROM milestone_plans WHERE project=? AND approved IS NOT NULL",
            (issue.project,),
        ).fetchone()[0]
        or 0
    )
    latest = project(store.db, issue, revision)
    latest_edges = plan_requirements(issue.events)
    draft_edges = latest_edges
    draft = latest
    if pin is not None:
        match = PIN.fullmatch(pin)
        require(match and int(match[1]) <= len(issue.events), "Unknown handoff pin.")
        draft = project(store.db, Feature(issue.events[: int(match[1])]), int(match[2]))
        draft_edges = plan_requirements(issue.events[: int(match[1])])
        require(
            token(identity["issue_id"], draft, draft_edges) == pin, "Pin does not match this local plan."
        )
    delta = changes(draft, latest)
    if any(e["kind"] == "correct" for e in issue.events[draft["events"] :]):
        delta["titles_changed"] = True
    if pin is not None and any(event.get("context") for event in issue.events[int(match[1]) :]):
        delta["description_changed"] = True
    if draft_edges != latest_edges:
        delta["dependencies_changed"] = True
    return dict(
        pin=token(identity["issue_id"], draft, draft_edges),
        draft=draft,
        delta=delta,
        outdated=any(delta.values()),
        current_pin=token(identity["issue_id"], latest, latest_edges),
        current_prs=latest["prs"],
        current_milestone=revision,
    )


# Review order only. The publisher does not send task readiness or ownership.
REVIEW_ORDER = ("failed", "waiting", "active", "suspended", "todo")


def pickup_tasks(tasks):
    """Keep unfinished leaves and their ancestors in a selected snapshot."""
    buckets = {state: [] for state in REVIEW_ORDER}
    groups = []
    needed = set()
    for task in tasks:
        if task["status"] == "group":
            groups.append(task)
        elif task["status"] != "done":
            buckets[task["status"]].append(task)
            needed.add(task["parent"])
    # Parents precede children. Include each relevant ancestor only once.
    for group in reversed(groups):
        if group["id"] in needed:
            needed.add(group["parent"])
    items = [task for batch in buckets.values() for task in batch]
    return [g for g in groups if g["id"] in needed], items


def remaining(report):
    doc = report["draft"]
    groups, items = pickup_tasks(doc["tasks"])
    return dict(report, draft=dict(doc, tasks=groups + items, remaining=len(items)))


def render(report):
    doc = report["draft"]
    milestone_plan = (
        f"Milestone plan v{doc['milestone_revision']}"
        if doc["milestone_revision"]
        else "No approved milestone plan"
    )
    lines = [
        f"{doc['key']} · {doc['title']}",
        f"{milestone_plan} · {doc['done']}/{doc['total']} tasks" if doc["total"] else "Planning · no tasks",
        "Delivery recorded" if doc["delivery"] else "Delivery unconfirmed",
    ]
    if "remaining" in doc:
        lines.append(f"{doc['remaining']} left" if doc["total"] else "No tasks planned")
    if doc["roadmap"]:
        lines.append(roadmap.describe(doc["roadmap"]))
    for task in doc["tasks"]:
        parent = f" under #{task['parent']}" if task["parent"] else ""
        milestone = f" · {task['milestone']}" if task["milestone"] else ""
        if "remaining" in doc and task["test"]:
            milestone += " · Test"
        lines.append(f"#{task['id']}{parent} · {task['name']} · {task['status']}{milestone}")
    for pr in doc["prs"]:
        lines.append(f"{pr['ref']} · {pr['status']} · {pr['head'] or 'head unknown'}")
    return "\n".join(lines)


def comparison(report):
    d = report["delta"]
    if not report["outdated"]:
        return "No plan changes since this pin."
    lines = ["Plan changed. Review before continuing."]
    for key in ("added", "removed", "changed"):
        if d[key]:
            lines.append(key.title() + " tasks · " + ", ".join(f"#{n}" for n in d[key]))
    if d["milestone_changed"]:
        lines.append(f"Current milestone plan v{report['current_milestone']}")
    if d.get("titles_changed"):
        lines.append("Issue or task title corrected. Review the current plan.")
    if d.get("description_changed"):
        lines.append("Description changed. Review the current issue.")
    if d.get("dependencies_changed"):
        lines.append("Dependencies changed. Review current requirements in Hierarchy.")
    if d["roadmap_changed"]:
        lines.append("Roadmap changed")
    if d["delivery_changed"]:
        lines.append("Delivery changed")
    if d["prs_changed"]:
        lines.append("Pull requests changed. Recheck evidence for current heads.")
        lines.extend(
            f"{p['ref']} · {p['status']} · {p['head'] or 'head unknown'}" for p in report["current_prs"]
        )
    return "\n".join(lines)
