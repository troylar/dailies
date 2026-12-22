"""Project plans reference existing leaf tasks. They never edit a feature's history."""

import hashlib
import json
import re
from collections import Counter, defaultdict
from datetime import date, datetime
from itertools import islice
from pathlib import Path
from typing import NamedTuple

from . import policy, privacy, projects, sharing
from .tracker import IDLE, Feature, combine_estimates, is_description, require, scoped_eta, task_history


def load_plan(path):
    try:
        return policy.load_yaml(Path(path).expanduser().read_text(encoding="utf-8"))
    except UnicodeError as exc:
        raise policy.ConfigError("Expected a UTF-8 milestone plan.") from exc


class TaskTree(NamedTuple):
    parents: dict[int, int]  # Task ID to parent ID. 0 is the issue itself.
    added: dict[int, float]  # Task ID to the time it was added, in Unix seconds.


def task_tree(feature) -> TaskTree:
    return TaskTree(
        {t.id: t.parent for t in feature.tasks.values()},
        {e["id"]: e["at"] for e in feature.events if e["kind"] == "add"},
    )


def place_new_tasks(
    approved: dict[int, str], tree: TaskTree, leaves, since: float
) -> tuple[dict[int, str], int]:
    """Give one issue's tasks added after an approval a milestone. The approved plan stays unchanged.

    A subtask follows its parent task. Any other task joins the milestone that holds the rest of its
    group or issue. When those are split between milestones, a guess would make each percentage wrong,
    so the task stays unassigned. Return the new placements and how many tasks were left for that reason.
    Tasks that the approver already saw and left out stay out.
    """
    waiting = [task for task in leaves if task not in approved]
    if not approved or not waiting:
        return {}, 0

    def path(task):
        while task:
            yield task
            task = tree.parents[task]
        yield 0

    holders = defaultdict(set)
    for task, milestone in approved.items():
        for ancestor in path(task):
            holders[ancestor].add(milestone)
    placed, unclear = {}, 0
    for task in waiting:
        parent = next((step for step in path(task) if step in approved), None)
        if parent is not None:
            placed[task] = approved[parent]
        elif tree.added[task] > since:
            # The nearest group that existed at approval decides, or else the issue.
            group = next(step for step in path(task) if not step or tree.added[step] <= since)
            if len(holders[group]) == 1:
                (placed[task],) = holders[group]
            else:
                unclear += len(holders[group]) > 1
    return placed, unclear


def issue_memberships(feature, goals, since):
    """Group this issue's current leaves in approved order, with later tasks where they count."""
    remaining = {t.id: t.status == "done" for t in feature.leaves()}
    approved = {task: goal["id"] for goal in goals for task in goal["tasks"].get(feature.key, ())}
    placed, _ = place_new_tasks(approved, task_tree(feature), remaining, since)
    members = defaultdict(list)
    for task, milestone in (approved | placed).items():
        members[milestone].append(task)
    result = []
    for goal in goals:
        states = [remaining.pop(n) for n in members[goal["id"]] if n in remaining]
        if states:
            result.append(dict(id=goal["id"], name=goal["name"], done=sum(states), total=len(states)))
    if remaining:
        result.append(dict(id=None, name="Unassigned", done=sum(remaining.values()), total=len(remaining)))
    return result


def assignments(goals):
    return {
        (key, task): goal["id"] for goal in goals for key, tasks in goal["tasks"].items() for task in tasks
    }


def validate(doc, project, leaves):
    """A plan is a complete replacement. Missing tasks remain visible as unassigned."""
    require(
        isinstance(doc, dict) and not doc.keys() - {"version", "project", "source", "base", "milestones"},
        "Expected version, project, optional source and base, and milestones.",
    )
    require(type(doc.get("version")) is int and doc["version"] == 1, "Expected milestone plan version 1.")
    require(doc.get("project") == project, "Plan project does not match the selected project.")
    goals = doc.get("milestones")
    require(isinstance(goals, list), "Expected a list of milestones.")
    ids, names, assigned = set(), {"unassigned"}, set()
    goals = [
        dict(g, tasks=g["tasks"].copy()) if isinstance(g, dict) and isinstance(g.get("tasks"), dict) else g
        for g in goals
    ]
    by_issue = {}
    for issue, task_id in leaves:
        by_issue.setdefault(issue, []).append(task_id)
    for goal in goals:
        require(
            isinstance(goal, dict) and goal.keys() == {"id", "name", "goal", "tasks"},
            "Each milestone needs id, name, goal and tasks.",
        )
        uid = goal["id"]
        require(
            isinstance(uid, str) and re.fullmatch(r"[a-z][a-z0-9_-]{0,63}", uid) and uid != "unassigned",
            "Use a lowercase milestone ID such as pilot-ready.",
        )
        require(
            policy.label(goal["name"]) and policy.label(goal["goal"]),
            "Supply a single-line milestone name and success condition.",
        )
        require(uid not in ids and goal["name"].casefold() not in names, "Duplicate milestone ID or name.")
        ids.add(uid)
        names.add(goal["name"].casefold())
        require(isinstance(goal["tasks"], dict), "Map each feature to a list of leaf IDs, or use {}.")
        for key, tasks in goal["tasks"].items():
            if tasks == "all":
                tasks = goal["tasks"][key] = sorted(by_issue.get(key, []))
            require(
                policy.label(key) and isinstance(tasks, list) and tasks, "Expected a feature and task IDs."
            )
            for task in tasks:
                require(type(task) is int and task > 0, "Task IDs must be positive integers.")
                ref = key, task
                require(ref in leaves, f"{key} #{task} is not a current leaf in {project}.")
                require(ref not in assigned, f"{key} #{task} belongs to more than one entry.")
                assigned.add(ref)
    return goals


def changes(old, new):
    before = {g["id"]: g for g in old}
    after = {g["id"]: g for g in new}
    source, dest = assignments(old), assignments(new)
    return {
        "created": [uid for uid in after if uid not in before],
        "removed": [uid for uid in before if uid not in after],
        "order": list(after) if list(before) != list(after) else None,
        "edited": [
            {
                "id": uid,
                "before": {k: before[uid][k] for k in ("name", "goal")},
                "after": {k: after[uid][k] for k in ("name", "goal")},
            }
            for uid in after
            if uid in before and any(before[uid][k] != after[uid][k] for k in ("name", "goal"))
        ],
        "moves": [
            {"feature": key, "task": task, "from": source.get((key, task)), "to": dest.get((key, task))}
            for key, task in sorted(source.keys() | dest.keys())
            if source.get((key, task)) != dest.get((key, task))
        ],
    }


RELEASE_PAGE_SIZE = 20


def _page_bounds(count: int, page: int) -> tuple[int, int, int]:
    require(1 <= page <= 10**7, "Invalid release issue page.")
    pages = max(1, (count + RELEASE_PAGE_SIZE - 1) // RELEASE_PAGE_SIZE)
    page = min(page, pages)
    return page, pages, (page - 1) * RELEASE_PAGE_SIZE


def roadmap(
    report: dict, releases: list[str], *, delivery_filter=None, remaining=False, page=1, titles=None
) -> dict:
    """Aggregate disjoint approved milestones in plan order without replaying tasks."""
    wanted = set(releases)
    groups = [g for g in report["milestones"] if g["id"] in wanted]
    included = [g["id"] for g in groups]
    missing = sorted(wanted.difference(included))
    changed = [g["id"] for g in groups if g["scope_changes"]]
    fields = ("done", "total", "left", "blocked", "finished_today", "active", "stale")
    counts = {key: sum(g[key] for g in groups) for key in fields}
    percent = None
    if counts["total"] and not missing and not changed:
        percent = 100 * counts["done"] // counts["total"]
    # One issue can contribute leaves to several selected milestones.
    issues = {t["feature"]: t["issue_delivery"] for g in groups for t in g["tasks"]}
    states = Counter(issues.values())
    delivery = dict(
        issues=len(issues),
        delivered=states["delivered"],
        pending=states["pending"],
        unplanned=states["unplanned"],
    )
    result = dict(
        included=included, missing=missing, changed=changed, percent=percent, delivery=delivery, **counts
    )
    if remaining:
        require(delivery_filter is None, "Choose remaining tasks or issue delivery.")
        page, pages, offset = _page_bounds(counts["left"], page)
        leaves = ((group, task) for group in groups for task in group["tasks"] if task["status"] != "done")
        items = [
            dict(
                milestone=g["id"],
                milestone_name=g["name"],
                key=t["feature"],
                task=t["task"],
                name=t["name"],
                status=t["status"],
            )
            for g, t in islice(leaves, offset, offset + RELEASE_PAGE_SIZE)
        ]
        result["remaining_page"] = dict(
            filter="remaining", page=page, pages=pages, count=counts["left"], items=items
        )
    if delivery_filter is not None:
        from .reports import DELIVERY_FILTERS

        require(delivery_filter in DELIVERY_FILTERS, "Unknown delivery filter.")
        wanted_state = "unplanned" if delivery_filter == "unknown" else delivery_filter
        matches = [key for key, state in issues.items() if state == wanted_state]
        page, pages, offset = _page_bounds(len(matches), page)
        # Preserve first occurrence in approved order. Count only selected leaves.
        rows = {
            key: dict(key=key, title=titles[key], done=0, total=0)
            for key in matches[offset : offset + RELEASE_PAGE_SIZE]
        }
        for group in groups:
            for task in group["tasks"]:
                if task["feature"] in rows:
                    row = rows[task["feature"]]
                    row["total"] += 1
                    row["done"] += task["status"] == "done"
        result["delivery_page"] = dict(
            filter=delivery_filter, page=page, pages=pages, count=len(matches), items=list(rows.values())
        )
    return result


def totals(items):
    states = Counter(item["status"] for item in items)
    n = len(items)
    return dict(
        total=n,
        done=states["done"],
        left=n - states["done"],
        percent=100 * states["done"] // n if n else None,
        blocked=states["waiting"] + states["failed"],
        active=states["active"],
        stale=states["stale"],
        finished_today=sum(item["finished_today"] for item in items),
    )


def compare(
    project: str,
    active: int,
    old: list,
    proposed: list,
    leaves: dict,
    releases: list[str] | None,
    before: dict,
    retired: list[dict],
) -> dict:
    """Hold task status fixed while comparing the current assignments, `before`, with a proposal."""
    names = [{g["id"]: g["name"] for g in plan} for plan in (old, proposed)]
    order = list(names[1] | names[0])
    selected = set(releases or order)
    require(selected.issubset(order), "Unknown milestone. Choose an ID in the approved or proposed plan.")
    after = assignments(proposed)
    retired = Counter(ref["milestone"] for ref in retired)
    groups = [defaultdict(list), defaultdict(list)]
    assigned = [[], []]
    entered, exited = [], []
    moved = 0
    for key, task in leaves.items():
        source, target = before.get(key), after.get(key)
        for index, uid in enumerate((source, target)):
            groups[index][uid].append(task)
            if uid in selected:
                assigned[index].append(task)
        if source in selected and target in selected:
            moved += int(source != target)
        elif target in selected:
            entered.append(task)
        elif source in selected:
            exited.append(task)

    def counts(tasks, changed=0):
        summary = totals(tasks)
        if changed:
            summary["percent"] = None
        return dict(summary, retired=changed)

    return dict(
        project=project,
        approved=f"v{active}" if active else None,
        before=counts(assigned[0], sum(retired[k] for k in selected)),
        proposed=counts(assigned[1]),
        entered=counts(entered),
        exited=counts(exited),
        moved=moved,
        unassigned=dict(before=counts(groups[0][None]), proposed=counts(groups[1][None])),
        milestones=[
            dict(
                id=uid,
                before_name=names[0].get(uid),
                proposed_name=names[1].get(uid),
                before=counts(groups[0][uid], retired[uid]),
                proposed=counts(groups[1][uid]),
            )
            for uid in order
            if uid in selected
        ],
    )


class FeatureScope(NamedTuple):
    title: str
    tasks: dict
    today: Counter
    children: dict
    tree: TaskTree
    identity: bytes
    unfinished: dict
    history: tuple
    paused: bool


def day_scope(feature, midnight):
    """Summarize the change in open leaves from midnight or the initial plan."""
    initial_plan = feature.events[0]["at"] >= midnight
    if feature.events[0]["at"] < midnight:
        earlier = Feature(e for e in feature.events if e["at"] < midnight)
        initial = {t.id for t in earlier.leaves()}
        done = {t.id for t in earlier.leaves() if t.status == "done"}
    else:
        initial = feature.original if feature.original is not None else {t.id for t in feature.leaves()}
        done = set()
    leaves = feature.leaves()
    current = {task.id for task in leaves}
    finished = {task.id for task in leaves if task.status == "done"}
    today = Counter(
        opening=len(initial - done),
        added=len(current - initial),
        removed=len((initial - done) - current),
        reopened=len((done & current) - finished),
        finished=len(finished - done),
        remaining=len(current - finished),
    )
    return today, initial_plan, finished - done


def project_tasks(feature, midnight):
    """Keep current leaves plus a small local-day baseline for the live view."""
    today, _, finished_today = day_scope(feature, midnight)
    delivery = "pending" if feature.delivery.stages else "unplanned"
    if feature.delivery.finished:
        delivery = "delivered"
    tasks = {}
    for t in feature.leaves():
        tasks[(feature.key, t.id)] = dict(
            feature=feature.key,
            task=t.id,
            name=t.name,
            status=t.status,
            user=t.user,
            agent=t.actor,
            detail=t.detail,
            since=t.since,
            test=t.test,
            finished_today=t.id in finished_today,
            issue_delivery=delivery,
        )
    # Include the tree, not just numeric IDs. Copies of one database can diverge
    # at the same event sequence. Hash once per changed feature.
    tree = [(t.id, t.parent, t.name, t.test, t.status == "dropped") for t in feature.tasks.values()]
    identity = hashlib.sha256(json.dumps([feature.key, feature.title, tree]).encode()).digest()
    children = {t.id: t.children for t in feature.tasks.values() if t.children}
    leaves = feature.leaves()
    return FeatureScope(
        feature.title,
        tasks,
        today,
        children,
        task_tree(feature),
        identity,
        {a.id: a for a in leaves if a.status != "done"},
        task_history(leaves),
        feature.paused,
    )


def _check_in(event):
    return event["kind"] == "note" and event.get("check_in") is True and not is_description(event)


class ProjectScope:
    """Reusable leaf projection without a database connection."""

    def __init__(self):
        self.features = {}
        self.day = None
        self.revision = 0
        self.review_revision = 0


class Project:
    """One consistent SQLite read per report, refreshing only changed features."""

    def __init__(self, store, project, *, scope=None):
        self.store = store
        self.db = store.db
        self.project = project
        self.source = self.db.execute("SELECT value FROM metadata WHERE key='source'").fetchone()[0]
        self.scope = scope or ProjectScope()

    def _refresh(self, now):
        day = date.fromtimestamp(now)
        if day != self.scope.day:
            self.scope.day = day
            self.scope.revision = 0
            self.scope.review_revision = 0
            self.scope.features.clear()
        midnight = datetime.combine(day, datetime.min.time()).timestamp()
        changed = self.db.execute(
            "SELECT feature,revision FROM summaries WHERE project=? AND revision>? ORDER BY revision",
            (self.project, self.scope.revision),
        )
        for key, seq in changed:
            feature = self.store.read(key)
            self.scope.features[key] = project_tasks(feature, midnight)
            # Refresh every event, but only pin proposals to reviewable changes.
            # Descriptions also use note events with check_in=True.
            trailing = 0
            # Every history begins with a plan, so this always reaches a boundary.
            while _check_in(feature.events[-1 - trailing]):
                trailing += 1
            review = seq
            if trailing:
                # Sequence numbers interleave across issues. Seek by feature
                # rather than subtracting the number of notes from the cursor.
                (review,) = self.db.execute(
                    "SELECT seq FROM events WHERE feature=? ORDER BY seq DESC LIMIT 1 OFFSET ?",
                    (key, trailing),
                ).fetchone()
            self.scope.review_revision = max(self.scope.review_revision, review)
            self.scope.revision = seq
        require(
            self.scope.features,
            f"No features in project {self.project}. Use dailies list to find a project.",
        )
        leaves = {}
        daily = Counter()
        for scope in self.scope.features.values():
            for ref, task in scope.tasks.items():
                leaves[ref] = (
                    dict(task, status="stale")
                    if task["status"] == "active" and now - task["since"] > IDLE
                    else task
                )
            daily.update(scope.today)
        return leaves, dict(daily)

    def issue_summary(self, feature):
        """Use the caller's read transaction without replaying other issues."""
        revision, goals, since = self._latest(True)
        return issue_memberships(feature, goals, since) if revision else None

    def current(self, now):
        """Read the approved plan inside the caller's snapshot."""
        leaves, today = self._refresh(now)
        active, goals, since = self._latest(True)
        return self._report(goals, leaves, today, self._base(active, goals), active, now, since)

    def _assign(self, goals, leaves, since):
        """Map tasks to milestones, with those added after the approval in `since`, if any."""
        mapping = assignments(goals)
        if since is None:
            return mapping, {}, 0
        approved, open_tasks = defaultdict(dict), defaultdict(list)
        for (key, task), milestone in mapping.items():
            approved[key][task] = milestone
        for key, task in leaves:
            if (key, task) not in mapping:
                open_tasks[key].append(task)
        placed, unclear = {}, 0
        for key, tasks in open_tasks.items():
            found, left = place_new_tasks(approved[key], self.scope.features[key].tree, tasks, since)
            placed.update(((key, task), milestone) for task, milestone in found.items())
            unclear += left
        return mapping, placed, unclear

    def _base(self, active, goals):
        digest = hashlib.sha256(self.source.encode())
        # Independent copies can approve different plans at the same revision.
        digest.update(json.dumps(goals, sort_keys=True).encode())
        for key in sorted(self.scope.features):
            digest.update(self.scope.features[key].identity)
        return f"v{active}/{self.scope.review_revision}/{digest.hexdigest()}"

    def _retired(self, mapping, placed, leaves):
        """List approved tasks that left the plan. A split task whose parts are all counted has not."""
        for key, task in sorted(mapping.keys() - leaves.keys()):
            tree = self.scope.features[key].children
            pending = list(tree.get(task, ()))
            successors = []
            while pending:
                child = pending.pop()
                if (key, child) in leaves:
                    successors.append(child)
                else:
                    pending.extend(tree.get(child, ()))
            if successors and all((key, child) in placed for child in successors):
                continue
            yield dict(
                feature=key,
                task=task,
                milestone=mapping[key, task],
                reason="split" if task in tree else "dropped",
                successors=sorted(successors),
            )

    def verify_capture(self, approved: str, features: set[str]) -> None:
        """Under the publication lock, reject newer approval or selected issue events."""
        revision, _, _ = self._latest(True)
        require(f"v{revision}" == approved, "Approved plan changed. Review the selection again.")
        changed = self.db.execute(
            "SELECT feature FROM summaries WHERE project=? AND revision>?",
            (self.project, self.scope.revision),
        )
        require(
            features.isdisjoint(key for (key,) in changed),
            "Selected work changed. Review the roadmap and try again.",
        )

    def _latest(self, approved):
        condition = "AND approved IS NOT NULL" if approved else ""
        row = self.db.execute(
            "SELECT revision,plan,approved FROM milestone_plans WHERE project=? "
            + condition
            + " ORDER BY revision DESC LIMIT 1",
            (self.project,),
        ).fetchone()
        return (row[0], json.loads(row[1]), row[2]) if row else (0, [], None)

    def _history(self):
        rows = self.db.execute(
            """SELECT revision,base,created,author,agent,approved,approver
               FROM milestone_plans WHERE project=? ORDER BY revision DESC""",
            (self.project,),
        )
        return [
            dict(
                draft=f"v{rev}",
                base=base,
                created=created,
                author=author,
                agent=agent,
                approved=approved,
                approver=approver,
            )
            for rev, base, created, author, agent, approved, approver in rows
        ]

    def run(
        self, operation="show", *, document=None, draft=None, user="", agent="", now=None, releases=None
    ):
        """Pin each proposal to both the approved plan and the project review cursor."""
        with self.db:
            self.db.execute("BEGIN IMMEDIATE" if operation in ("draft", "apply") else "BEGIN")
            now = self.store.clock() if now is None else now
            if operation == "export":
                sharing.permit(self.store)
            if operation == "history":
                return {"project": self.project, "history": self._history()}
            if operation == "show":
                return self.current(now)
            leaves, today = self._refresh(now)
            active, old, since = self._latest(True)
            base = self._base(active, old)
            if operation == "export" and draft:
                require(re.fullmatch(r"v[1-9][0-9]{0,17}", draft), "Expected a draft ID such as v1.")
                entry = self.db.execute(
                    "SELECT base,plan FROM milestone_plans WHERE project=? AND revision=?",
                    (self.project, int(draft[1:])),
                ).fetchone()
                require(entry, "Unknown milestone draft.")
                return dict(
                    version=1,
                    project=self.project,
                    source=self.source,
                    base=entry[0],
                    milestones=json.loads(entry[1]),
                )
            if operation == "export":
                # Start the next revision from what counts today: without obsolete references, and with
                # the tasks added since approval. Leaving those out would drop them from the percentage.
                _, placed, _ = self._assign(old, leaves, since)
                later = defaultdict(list)
                for (key, task), milestone in placed.items():
                    later[milestone, key].append(task)
                for goal in old:
                    current = {
                        k: [i for i in ids if (k, i) in leaves] + sorted(later[goal["id"], k])
                        for k, ids in goal["tasks"].items()
                    }
                    goal["tasks"] = {k: ids for k, ids in current.items() if ids}
                return dict(version=1, project=self.project, source=self.source, base=base, milestones=old)
            latest, _, _ = self._latest(False)
            if operation in ("draft", "compare"):
                privacy.screen((self.project, user, agent, document), "milestone draft")
                goals = validate(document, self.project, leaves)
                # A handwritten first plan may omit both fields. Exported plans
                # are tied to the original database, even before any approval.
                if active or "source" in document or "base" in document:
                    require(
                        document.get("source") == self.source,
                        "Missing source or different database. Export a local plan and remap the task IDs.",
                    )
                    require(
                        document.get("base") == base,
                        "Missing or stale base. Export the current plan before editing.",
                    )
                if operation == "compare":
                    mapping, placed, _ = self._assign(old, leaves, since)
                    retired = list(self._retired(mapping, placed, leaves))
                    return compare(
                        self.project, active, old, goals, leaves, releases, mapping | placed, retired
                    )
                revision = latest + 1
                self.db.execute(
                    """INSERT INTO milestone_plans(project,revision,base,plan,created,author,agent)
                       VALUES (?,?,?,?,?,?,?)""",
                    (self.project, revision, base, json.dumps(goals), now, user, agent),
                )
                projects.register(self.db, self.project, now, user, self.store.origin)
                stale = False
            else:
                require(operation in ("diff", "apply"), "Unknown milestone operation.")
                require(operation != "apply" or draft, "Select a draft with --draft vN.")
                draft = draft or f"v{latest}"
                require(
                    isinstance(draft, str) and re.fullmatch(r"v[1-9][0-9]{0,17}", draft),
                    "Expected a draft ID such as v1. Create a draft first.",
                )
                revision = int(draft[1:])
                row = self.db.execute(
                    "SELECT base,plan,approved FROM milestone_plans WHERE project=? AND revision=?",
                    (self.project, revision),
                ).fetchone()
                require(row, "Unknown milestone draft.")
                draft_base, raw, approved = row
                goals = json.loads(raw)
                stale = base != draft_base
                if operation == "apply":
                    privacy.screen((user, goals), "milestone approval")
                    require(approved is None, "This plan was already applied.")
                    require(
                        not stale and revision == latest,
                        "Stale or superseded draft. Export, review and draft again.",
                    )
                    self.db.execute(
                        "UPDATE milestone_plans SET approved=?,approver=? WHERE project=? AND revision=?",
                        (now, user, self.project, revision),
                    )
                    projects.register(self.db, self.project, now, user, self.store.origin)
                    active = revision
                    base = self._base(active, goals)
                elif approved is not None:
                    raise policy.ConfigError("Already applied. Use milestones show or history.")
                else:
                    stale = stale or revision != latest
            result = self._report(goals, leaves, today, base, active, now)
            result.update(
                draft=f"v{revision}",
                applied=operation == "apply",
                stale_draft=stale,
                changes=changes(old, goals),
            )
            return result

    def _forecast(self, tasks, now, changed, unplanned=0):
        by_issue = defaultdict(list)
        for task in tasks:
            if task["status"] != "done":
                key = task["feature"]
                by_issue[key].append(self.scope.features[key].unfinished[task["task"]])
        estimates = []
        gaps = Counter()
        for key, todo in by_issue.items():
            scope = self.scope.features[key]
            reason, eta = ("Paused", None) if scope.paused else scoped_eta(todo, now, scope.history)
            if eta:
                estimates.append(eta)
            else:
                gaps[reason] += 1
        return dict(
            **combine_estimates(estimates, len(by_issue), changed or unplanned),
            gaps=dict(gaps),
            unplanned=unplanned,
            scope_changed=bool(changed),
        )

    def _report(self, goals, leaves, today, base, active, now, since=None):
        """Describe a plan. Pass `since` for an approved one, to count tasks added after that time."""
        groups = {g["id"]: dict(id=g["id"], name=g["name"], goal=g["goal"], tasks=[]) for g in goals}
        groups[None] = dict(
            id=None, name="Unassigned", goal="Choose a milestone in the next draft.", tasks=[]
        )
        mapping, placed, unclear = self._assign(goals, leaves, since)
        for ref in sorted(leaves):
            groups[mapping.get(ref, placed.get(ref))]["tasks"].append(leaves[ref])
        retired = list(self._retired(mapping, placed, leaves))
        added = Counter(placed.values())
        for group in groups.values():
            group.update(totals(group["tasks"]))
            group["added"] = added[group["id"]]
            group["scope_changes"] = []
        for ref in retired:
            group = groups[ref["milestone"]]
            group["scope_changes"].append(ref)
            # Don't present a smaller denominator as an approved completion.
            group["percent"] = None
        for group in groups.values():
            group["forecast"] = self._forecast(group["tasks"], now, group["scope_changes"])
        unassigned = groups.pop(None)
        return dict(
            project=self.project,
            base=base,
            approved=f"v{active}" if active else None,
            at=now,
            today=today,
            totals=totals(list(leaves.values())),
            forecast=self._forecast(
                leaves.values(), now, retired, sum(not s.tasks for s in self.scope.features.values())
            ),
            milestones=list(groups.values()),
            unassigned=unassigned,
            unclear=unclear,
            retired=retired,
        )
