"""Read-only watch sets. Each issue contributes its current leaves just once."""

import json
from collections import defaultdict
from graphlib import TopologicalSorter

from . import dependencies, dependency_impact, reports
from .display import span
from .tracker import combine_estimates, require, task_eta

LIMIT = 25
REASONS = {
    "Finished": "All planned tasks complete",
    "Learning": "Needs at least three timed completions on this issue",
    "Past range": "Work has exceeded its usual duration",
    "Parallel work": "Multiple tasks are running",
    "No tasks": "No tasks planned yet",
    "paused": "Resume work to estimate",
    "stale": "Needs a fresh update",
    "blocked": "Resolve the blocker to estimate",
    "waiting": "Wait duration unknown",
}


def progress(rows):
    return {
        "done": sum(row["done"] for row in rows),
        "total": sum(row["total"] for row in rows),
        "delivered": sum(row["status"] == "delivered" for row in rows),
        "issues": len(rows),
        "unplanned": sum(not row["total"] for row in rows),
    }


def work_order(db, members, requirements, timed):
    """Longest remaining task path at each endpoint, without a barrier between waves."""
    if not requirements:
        return None
    watched = {m["key"] for m in members}
    pending = {m["key"]: m["eta"] for m in members if m["done"] < m["total"]}
    unplanned = {m["key"] for m in members if not m["total"]}
    graph = {key: set() for key in pending}
    reasons = defaultdict(set)
    aliases = None
    for key, targets in requirements.items():
        for target in targets:
            if target.startswith(dependencies.LOCAL):
                upstream = target.removeprefix(dependencies.LOCAL)
            else:
                if aliases is None:
                    _, aliases = dependencies.index(db)
                matches = aliases[target]
                if len(matches) != 1:
                    reasons[key].add("Ambiguous" if matches else "Unresolved")
                    continue
                upstream = next(iter(matches))
            if upstream not in watched:
                reasons[key].add("Outside watchlist")
            elif upstream in unplanned:
                reasons[key].add("Unplanned prerequisite")
            elif upstream in pending:
                graph[key].add(upstream)
    impact = dependency_impact.rank(graph)
    for key in impact["cycles"]:
        reasons[key].add("Dependency cycle")
    if reasons:
        problems = {key: " · ".join(sorted(items)) for key, items in sorted(reasons.items())}
        return dict(seconds=None, first=[], after=[], problems=problems, impact=impact)
    sorter = TopologicalSorter({key: sorted(graph[key]) for key in sorted(graph)})
    order = list(sorter.static_order())
    finish = {}
    if timed:
        for key in order:
            finish[key] = [
                seconds + max((finish[parent][i] for parent in graph[key]), default=0)
                for i, seconds in enumerate(pending[key])
            ]
    return dict(
        seconds=[max(part) for part in zip(*finish.values(), strict=True)] if timed else None,
        first=sorted(key for key in order if not graph[key]),
        after=[dict(key=key, needs=sorted(graph[key])) for key in order if graph[key]],
        problems={},
        impact=impact,
    )


def watch(store, keys, now):
    unique = dict.fromkeys(keys)
    require(0 < len(unique) <= LIMIT, "Watch 1–25 different issues.")
    members = []
    estimates = []
    requirements = {}
    missing = []
    for key in unique:
        feature = store.read(key)
        if not feature.key:
            missing.append(key)
            continue
        row = reports.overview(feature, now)
        if row["done"] < row["total"] and (edges := dependencies.current(feature.events)):
            requirements[key] = edges
        reason, estimate = task_eta(feature, now)
        if row["status"] in ("paused", "stale", "blocked", "waiting"):
            reason, estimate = row["status"], None
        if estimate:
            estimates.append(estimate)
        members.append(
            dict(
                key=key,
                title=row["title"],
                project=row["project"],
                status=row["status"],
                done=row["done"],
                total=row["total"],
                reason=REASONS.get(reason, reason),
                eta=estimate,
            )
        )
    result = progress(members)
    needed = sum(m["done"] < m["total"] for m in members)
    timing = combine_estimates(estimates, needed, missing or result["unplanned"])
    return dict(
        **result,
        order=work_order(store.db, members, requirements, timing["serial"]),
        members=members,
        missing=missing,
        **timing,
    )


def display(group, as_json):
    if as_json:
        print(json.dumps(group))
        return
    if source := group.get("dashboard"):
        print(f"{source['id']} · layout v{source['revision']} · current task snapshot")
    done, total = group["done"], group["total"]
    percent = f"{100 * done // total}%" if total else "No tasks"
    print(
        f"{percent} · {done}/{total} tasks · {total - done} left · {group['delivered']}/{group['issues']} delivered"
    )
    if order := group["order"]:
        if order["problems"]:
            print("Check dependencies before estimating the order")
            for key, reason in order["problems"].items():
                print(key, reason, sep=" · ")
        else:
            if order["seconds"]:
                print("With dependencies ·", span(order["seconds"]))
            print("No remaining task prerequisites ·", ", ".join(order["first"]))
            for step in order["after"]:
                print(step["key"], "after", ", ".join(step["needs"]))
        if order["impact"]["ranking"] or order["impact"]["cycles"]:
            dependency_impact.display(order["impact"])
        print("Task order only. Confirm conditions and delivery separately.")
    if group["serial"]:
        if group["order"]:
            print("Ignoring dependencies")
        print(
            f"Remaining task time · sequential {span(group['serial'])} · fully parallel {span(group['parallel'])}"
        )
        print("Assumes uninterrupted work. Excludes future waits and delivery.")
    elif group["missing"] or group["unplanned"]:
        print(f"No combined forecast · {len(group['missing'])} missing · {group['unplanned']} unplanned")
    elif not group["unfinished"]:
        print("All planned tasks complete. Check delivery separately.")
    else:
        print(
            f"No combined forecast · {group['estimated']}/{group['unfinished']} unfinished issues estimated"
        )
    for row in group["members"]:
        print(
            row["key"],
            row["title"],
            f"{row['done']}/{row['total']}",
            row["status"],
            span(row["eta"]) if row["eta"] else row["reason"],
            sep=" · ",
        )
    for key in group["missing"]:
        print("Missing issue ·", key)
