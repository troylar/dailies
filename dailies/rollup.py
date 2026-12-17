"""Read-only watch sets. Each issue contributes its current leaves just once."""

import json
from collections import defaultdict
from graphlib import TopologicalSorter

from . import dependencies, dependency_impact, reports
from .display import span
from .tracker import combine_estimates, require, scoped_eta, task_eta, task_history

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


def lacks_stages(row, status):
    return status != "delivered" and not row.get("delivery", {}).get("total")


def delivery_counts(issues, delivered, without_stages):
    return dict(
        issues=issues,
        delivered=delivered,
        without_stages=without_stages,
        pending_delivery=issues - delivered - without_stages,
    )


def delivery_text(group):
    if not group["issues"]:
        return "No issues in scope"
    if group["without_stages"] == group["issues"]:
        return f"Delivery unknown · {group['without_stages']} without stages"
    return (
        f"{group['delivered']} of {group['issues']} delivered · "
        f"{group['pending_delivery']} pending · {group['without_stages']} unknown (no stages)"
    )


def progress(rows, *, without_stages=None):
    """Slim projections supply the count before dropping stage metadata."""
    if without_stages is None:
        without_stages = sum(lacks_stages(row, row["status"]) for row in rows)
    return {
        "done": sum(row["done"] for row in rows),
        "total": sum(row["total"] for row in rows),
        **delivery_counts(len(rows), sum(row["status"] == "delivered" for row in rows), without_stages),
        "unplanned": sum(not row["total"] for row in rows),
    }


def task_batches(feature, edges, now, estimate):
    """Partition unfinished leaves once. Whole-issue links apply to every batch."""
    selected = dependencies.bindings(feature.events)
    if not selected:
        done, total = feature.counts()
        return {tuple(edges): (total - done, estimate)}, False
    invalid = False
    specific = defaultdict(set)
    for ref, ids in selected.items():
        for task_id in ids:
            task = feature.task(task_id)
            if task.children or task.status == "dropped":
                invalid = True
                continue  # Other links still contribute to cycles and impact.
            specific[task_id].add(ref)
    common = edges.keys() - selected.keys()
    leaves = feature.leaves()
    groups = defaultdict(list)
    for task in leaves:
        if task.status != "done":
            targets = common | specific.get(task.id, set())
            groups[tuple(sorted(targets))].append(task)
    history = task_history(leaves) if estimate else None
    return {
        targets: (len(tasks), scoped_eta(tasks, now, history)[1] if estimate else None)
        for targets, tasks in groups.items()
    }, invalid


def schedule(batches, resolved, finish, timed):
    """One worker per issue. Run available tasks while other prerequisites finish."""
    counts = defaultdict(int)
    releases = []
    for targets, (count, duration) in batches.items():
        needs = tuple(sorted({resolved[ref] for ref in targets if ref in resolved}))
        counts[needs] += count
        releases.append((needs, duration))
    groups = [dict(tasks=counts[needs], needs=list(needs)) for needs in sorted(counts)]
    if not timed:
        return groups, None
    result = []
    for i in range(3):
        ready = []
        for needs, duration in releases:
            start = max((finish[parent][i] for parent in needs), default=0)
            ready.append((start, duration[i]))
        elapsed = 0
        for start, seconds in sorted(ready):
            elapsed = max(elapsed, start) + seconds
        result.append(elapsed)
    return groups, result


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
    resolved = {}
    for key, (batches, invalid) in requirements.items():
        if invalid:
            reasons[key].add("Review dependency task selection")
        for target in sorted({ref for group in batches for ref in group}):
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
                resolved[target] = upstream
    impact = dependency_impact.rank(graph)
    for key in impact["cycles"]:
        reasons[key].add("Dependency cycle")
    if reasons:
        problems = {key: " · ".join(sorted(items)) for key, items in sorted(reasons.items())}
        return dict(seconds=None, first=[], after=[], problems=problems, impact=impact)
    sorter = TopologicalSorter({key: sorted(graph[key]) for key in sorted(graph)})
    order = list(sorter.static_order())
    finish = {}
    after = []
    for key in order:
        if not graph[key]:
            finish[key] = pending[key]
            continue
        groups, finish[key] = schedule(requirements[key][0], resolved, finish, timed)
        step = dict(key=key, needs=sorted(graph[key]))
        if len(groups) > 1:
            step["groups"] = groups
        after.append(step)
    return dict(
        seconds=[max(part) for part in zip(*finish.values(), strict=True)] if timed else None,
        first=sorted(key for key in order if not graph[key]),
        after=after,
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
    without_stages = 0
    for key in unique:
        feature = store.read(key)
        if not feature.key:
            missing.append(key)
            continue
        row = reports.overview(feature, now)
        without_stages += lacks_stages(row, row["status"])
        reason, estimate = task_eta(feature, now)
        if row["status"] in ("paused", "stale", "blocked", "waiting"):
            reason, estimate = row["status"], None
        if row["done"] < row["total"] and (edges := dependencies.current(feature.events)):
            batches, invalid = task_batches(feature, edges, now, estimate)
            # An empty target tuple means all selected work is already complete.
            if invalid or set(batches) != {()}:
                requirements[key] = batches, invalid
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
    result = progress(members, without_stages=without_stages)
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
    print(f"{percent} · {done}/{total} tasks · {total - done} left · {delivery_text(group)}")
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
                if "groups" not in step:
                    print(step["key"], "after", ", ".join(step["needs"]))
                    continue
                for batch in step["groups"]:
                    count = batch["tasks"]
                    unit = "task" if count == 1 else "tasks"
                    when = "can overlap" if order["seconds"] else "with no prerequisite"
                    if batch["needs"]:
                        when = "after " + ", ".join(batch["needs"])
                    print(f"{step['key']} · {count} {unit} {when}")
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
