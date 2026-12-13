"""Project plans reference existing leaf tasks. They never edit a feature's history."""

import json
import re
import time
from collections import Counter
from datetime import date, datetime
from pathlib import Path

from . import policy
from .tracker import IDLE, Feature, require


def load_plan(path):
    try:
        return policy.load_yaml(Path(path).expanduser().read_text(encoding="utf-8"))
    except UnicodeError as exc:
        raise policy.ConfigError("Expected a UTF-8 milestone plan.") from exc


def assignments(goals):
    return {
        (key, task): goal["id"] for goal in goals for key, tasks in goal["tasks"].items() for task in tasks
    }


def validate(doc, project, leaves):
    """A plan is a complete replacement. Missing tasks remain visible as unassigned."""
    require(
        isinstance(doc, dict) and not doc.keys() - {"version", "project", "base", "milestones"},
        "Expected version, project, optional base and milestones.",
    )
    require(type(doc.get("version")) is int and doc["version"] == 1, "Expected milestone plan version 1.")
    require(doc.get("project") == project, "Plan project does not match the selected project.")
    goals = doc.get("milestones")
    require(isinstance(goals, list), "Expected a list of milestones.")
    ids, names, assigned = set(), {"unassigned"}, set()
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


def project_tasks(feature, midnight):
    """Keep only current leaves plus a small local-day baseline for the live view."""
    if feature.events[0]["at"] < midnight:
        earlier = Feature(e for e in feature.events if e["at"] < midnight)
        initial = {t.id for t in earlier.leaves()}
        done = {t.id for t in earlier.leaves() if t.status == "done"}
    else:
        initial = feature.original if feature.original is not None else {t.id for t in feature.leaves()}
        done = set()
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
            finished_today=t.status == "done" and t.id not in done,
        )
    current = {i for _, i in tasks}
    finished = {i for (_, i), t in tasks.items() if t["status"] == "done"}
    today = Counter(
        opening=len(initial - done),
        added=len(current - initial),
        removed=len((initial - done) - current),
        reopened=len((done & current) - finished),
        finished=len(finished - done),
        remaining=len(current - finished),
    )
    return tasks, today


class Project:
    """One consistent SQLite read per report, refreshing only changed features."""

    def __init__(self, store, project):
        self.store = store
        self.db = store.db
        self.project = project
        self.cache = {}
        self.day = None
        self.revision = 0

    def _refresh(self, now):
        day = date.fromtimestamp(now)
        if day != self.day:
            self.day, self.revision, self.cache = day, 0, {}
        midnight = datetime.combine(day, datetime.min.time()).timestamp()
        changed = self.db.execute(
            "SELECT feature,revision FROM summaries WHERE project=? AND revision>? ORDER BY revision",
            (self.project, self.revision),
        )
        for key, seq in changed:
            self.cache[key] = project_tasks(self.store.read(key), midnight)
            self.revision = seq
        require(self.cache, f"No features in project {self.project}. Use dailies list to find a project.")
        leaves = {}
        daily = Counter()
        for tasks, today in self.cache.values():
            for ref, task in tasks.items():
                leaves[ref] = (
                    dict(task, status="stale")
                    if task["status"] == "active" and now - task["since"] > IDLE
                    else task
                )
            daily.update(today)
        return leaves, dict(daily)

    def _latest(self, approved):
        condition = "AND approved IS NOT NULL" if approved else ""
        row = self.db.execute(
            "SELECT revision,plan FROM milestone_plans WHERE project=? "
            + condition
            + " ORDER BY revision DESC LIMIT 1",
            (self.project,),
        ).fetchone()
        return (row[0], json.loads(row[1])) if row else (0, [])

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

    def run(self, operation="show", *, document=None, draft=None, user="", agent="", now=None):
        """Pin each proposal to both the approved plan and the project event cursor."""
        with self.db:
            self.db.execute("BEGIN IMMEDIATE" if operation in ("draft", "apply") else "BEGIN")
            now = time.time() if now is None else now
            if operation == "history":
                return {"project": self.project, "history": self._history()}
            leaves, today = self._refresh(now)
            active, old = self._latest(True)
            base = f"v{active}/{self.revision}"
            if operation == "export" and draft:
                require(re.fullmatch(r"v[1-9][0-9]{0,17}", draft), "Expected a draft ID such as v1.")
                entry = self.db.execute(
                    "SELECT base,plan FROM milestone_plans WHERE project=? AND revision=?",
                    (self.project, int(draft[1:])),
                ).fetchone()
                require(entry, "Unknown milestone draft.")
                return dict(version=1, project=self.project, base=entry[0], milestones=json.loads(entry[1]))
            if operation == "export":
                # Prune obsolete references when starting the next revision.
                for goal in old:
                    goal["tasks"] = {
                        k: [i for i in ids if (k, i) in leaves]
                        for k, ids in goal["tasks"].items()
                        if any((k, i) in leaves for i in ids)
                    }
                return dict(version=1, project=self.project, base=base, milestones=old)
            if operation == "show":
                return self._report(old, leaves, today, base, active, now)
            latest, _ = self._latest(False)
            if operation == "draft":
                goals = validate(document, self.project, leaves)
                require(
                    document.get("base", base if not active else None) == base,
                    "Missing or stale base. Export the current plan before editing.",
                )
                revision = latest + 1
                self.db.execute(
                    """INSERT INTO milestone_plans(project,revision,base,plan,created,author,agent)
                       VALUES (?,?,?,?,?,?,?)""",
                    (self.project, revision, base, json.dumps(goals), now, user, agent),
                )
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
                source, raw, approved = row
                goals = json.loads(raw)
                stale = base != source
                if operation == "apply":
                    require(approved is None, "This plan was already applied.")
                    require(
                        not stale and revision == latest,
                        "Stale or superseded draft. Export, review and draft again.",
                    )
                    self.db.execute(
                        "UPDATE milestone_plans SET approved=?,approver=? WHERE project=? AND revision=?",
                        (now, user, self.project, revision),
                    )
                    active = revision
                    base = f"v{active}/{self.revision}"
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

    def _report(self, goals, leaves, today, base, active, now):
        groups = {g["id"]: dict(id=g["id"], name=g["name"], goal=g["goal"], tasks=[]) for g in goals}
        groups[None] = dict(
            id=None, name="Unassigned", goal="Choose a milestone in the next draft.", tasks=[]
        )
        mapping = assignments(goals)
        for ref, task in sorted(leaves.items()):
            groups[mapping.get(ref)]["tasks"].append(task)
        for group in groups.values():
            group.update(totals(group["tasks"]))
        unassigned = groups.pop(None)
        return dict(
            project=self.project,
            base=base,
            approved=f"v{active}" if active else None,
            at=now,
            today=today,
            totals=totals(list(leaves.values())),
            milestones=list(groups.values()),
            unassigned=unassigned,
            retired=[{"feature": k, "task": i} for k, i in sorted(mapping.keys() - leaves.keys())],
        )
