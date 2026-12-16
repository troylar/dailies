"""Private directed requirements. Resolve only explicit, qualified identities."""

import json
import sqlite3
from collections import defaultdict
from itertools import islice

from . import reports, team, team_checkpoints, team_view
from .tracker import IDLE, require

TOPIC = "dailies.dependencies.v1"
LOCAL = "local:"
LIMIT = 24


def current(events):
    for event in reversed(events):
        if event.get("dependency"):
            return event["payload"]
    return {}


def bindings(events):
    """Read task IDs from the last private dependency edit, outside the v1 edge payload."""
    for event in reversed(events):
        if event.get("dependency"):
            return event.get("dependency_tasks", {})
    return {}


def task_details(feature):
    def describe(task):
        result = dict(id=task.id, name=task.name, status="group" if task.children else task.status)
        if task.status == "active":
            result["expires"] = task.since + IDLE
        if task.status == "waiting":
            wait = task.waits[-1]
            result.update(on=wait["on"], since=wait["start"])
        return result

    return {ref: [describe(feature.task(i)) for i in ids] for ref, ids in bindings(feature.events).items()}


def update(
    db, feature, *, add=None, remove=None, condition=None, set_tasks=None, tasks=None, whole_issue=False
):
    """Validate references and task identity under the same lock as the append."""
    require(sum(bool(value) for value in (add, remove, set_tasks)) == 1, "Choose one dependency change.")
    require(not tasks or add or set_tasks, "Use --task with --add or --set-tasks.")
    require(not whole_issue or (set_tasks and not tasks), "Use --whole-issue with --set-tasks alone.")
    target = canonical(add or remove or set_tasks)
    scoped = dict(bindings(feature.events))
    if set_tasks:
        edges = current(feature.events)
        require(target in edges and not condition, "Choose an existing dependency without a condition.")
        require(tasks or whole_issue, "Give --task or --whole-issue to replace the task list.")
        require(scoped.get(target, []) != (tasks or []), "Task selection is already current.")
    else:
        edges = revise(db, feature, add=add, remove=remove, condition=condition)
    if tasks:
        require(isinstance(tasks, list) and all(type(i) is int for i in tasks), "Use numeric task IDs.")
        require(len(tasks) <= LIMIT and len(set(tasks)) == len(tasks), "Use up to 24 distinct task IDs.")
        for i in tasks:
            task = feature.task(i)
            require(not task.children and task.status != "dropped", "Choose a leaf task still in scope.")
        scoped[target] = list(tasks)
    else:
        scoped.pop(target, None)
    return edges, scoped


def canonical(raw):
    if raw.startswith(LOCAL):
        require(raw[len(LOCAL) :], "Specify a local issue after local:.")
        return raw
    target = team.reference(raw)
    require(
        target and len(target) <= 512, "Use local:KEY, owner/repo#N, a qualified issue URL or dailies:ID."
    )
    return target


def index(db):
    """Read projections once per graph request. No event replay or recursive SQL."""
    rows = {}
    aliases = defaultdict(set)
    for key, refs, edges in db.execute(
        """SELECT feature,json_extract(body,'$.refs'),json_extract(body,'$.dependencies') FROM summaries"""
    ):
        rows[key] = json.loads(edges) if edges else {}
        aliases[LOCAL + key].add(key)
        for raw in json.loads(refs):
            if ref := team.reference(raw):
                aliases[ref].add(key)
    return rows, aliases


def graph(rows, aliases):
    forward = defaultdict(set)
    reverse = defaultdict(set)
    for source, edges in rows.items():
        for target in edges:
            if len(aliases[target]) == 1:
                key = next(iter(aliases[target]))
                forward[source].add(key)
                reverse[key].add(source)
    return forward, reverse


def reachable(edges, key):
    visited = set()
    pending = [key]
    while pending:
        node = pending.pop()
        if node not in visited:
            visited.add(node)
            pending.extend(edges.get(node, ()))
    return visited


def routes(reverse: dict[str, set[str]], key: str) -> dict[str, tuple[int, str]]:
    """One shortest hop toward key per dependent, ordered by distance then key."""
    paths = {}
    frontier = [key]
    distance = 0
    while frontier:
        distance += 1
        layer = {}
        for parent in frontier:
            for child in reverse.get(parent, ()):
                if child != key and child not in paths:
                    # Sorted parents make shared paths deterministic across refreshes.
                    layer.setdefault(child, (distance, parent))
        frontier = sorted(layer)
        paths.update((child, layer[child]) for child in frontier)
    return paths


def cycle_links(
    key: str, forward: dict[str, set[str]], reverse: dict[str, set[str]]
) -> tuple[dict[str, str], set[str]]:
    """Find one in-cycle requirement per member and the selected issue's component.

    Iterative Kosaraju traversal. Visit only dependents of key, then follow
    prerequisites in decreasing finish order without leaving that selection.
    """
    remaining = set()
    finished = []
    stack = [(key, False)]
    while stack:
        node, exiting = stack.pop()
        if exiting:
            finished.append(node)
        elif node not in remaining:
            remaining.add(node)
            stack.append((node, True))
            stack.extend((child, False) for child in reverse.get(node, ()))

    links = {}
    shared = set()
    for root in reversed(finished):
        if root not in remaining:
            continue
        component = {root}
        remaining.remove(root)
        pending = [root]
        while pending:
            node = pending.pop()
            for need in forward.get(node, ()):
                if need in remaining:
                    remaining.remove(need)
                    component.add(need)
                    pending.append(need)
        if key in component:
            shared = component
        if len(component) > 1 or root in forward.get(root, ()):
            for member in component:
                # Prefer a navigable edge when a member also points to itself.
                links[member] = min((forward[member] & component) - {member}, default=member)
    return links, shared


def task_context(db, keys, now):
    """Load only the selected issue and the current page of dependents."""
    selected = {
        k: json.loads(raw)
        for k, raw in db.execute(
            "SELECT feature,json_extract(body,'$.dependency_tasks') FROM summaries WHERE feature IN ("
            + ",".join("?" for _ in keys)
            + ")",
            keys,
        )
        if raw
    }
    for conditions in selected.values():
        for tasks in conditions.values():
            for task in tasks:
                if task.get("expires", now) < now:
                    task["status"] = "stale"
    return selected


def scoped_requirements(edges, tasks):
    return [dict(target=ref, condition=condition, tasks=tasks.get(ref, [])) for ref, condition in edges]


def impact_page(
    db: sqlite3.Connection,
    paths: dict[str, tuple[int, str]],
    shared: set[str],
    links: dict[str, str],
    offset: int,
    rows: dict,
    aliases: dict,
    now: float,
) -> list[dict]:
    """Fetch only visible labels and counts in the same read transaction as the graph."""
    keys = list(islice(paths, offset, offset + LIMIT))
    if not keys:
        return []
    labels = {
        k: (title, project, done, total)
        for k, title, project, done, total in db.execute(
            "SELECT feature,json_extract(body,'$.title'),project,"
            "json_extract(body,'$.done'),json_extract(body,'$.total') FROM summaries WHERE feature IN ("
            + ",".join("?" for _ in keys)
            + ")",
            keys,
        )
    }
    scoped = task_context(db, keys, now)
    result = []
    for k in keys:
        edges = [(ref, condition) for ref, condition in rows[k].items() if aliases[ref] == {paths[k][1]}]
        item = dict(
            key=k,
            title=labels[k][0],
            project=labels[k][1],
            distance=paths[k][0],
            via=paths[k][1],
            done=labels[k][2],
            total=labels[k][3],
            conditions=[condition for _, condition in edges],
            cycle=k in shared,
            cycle_via=links.get(k),
        )
        if k in scoped:
            item["requirements"] = scoped_requirements(edges, scoped[k])
        result.append(item)
    return result


def revise(db, feature, *, add=None, remove=None, condition=None):
    target = canonical(add or remove)
    edges = dict(current(feature.events))
    if remove:
        require(target in edges and not condition, "Remove an existing dependency without a condition.")
        del edges[target]
        return edges
    require(
        condition and condition.strip() and condition.isprintable() and len(condition) <= 180,
        "Give a printable acceptance condition of 1–180 characters.",
    )
    require(
        len(edges) < LIMIT and target not in edges,
        "Duplicate dependency or 24 dependencies already recorded.",
    )
    rows, aliases = index(db)
    candidates = aliases[target]
    require(not target.startswith(LOCAL) or candidates, "Unknown local issue.")
    require(len(candidates) <= 1, "Multiple matching issues. Choose local:KEY.")
    if candidates:
        upstream = next(iter(candidates))
        require(all(upstream not in aliases[old] for old in edges), "Already linked to this issue.")
        forward, _ = graph(rows, aliases)
        require(feature.key not in reachable(forward, upstream), "Dependency would create a cycle.")
    edges[target] = condition.strip()
    return edges


def evidence(records, now):
    """Multiple publishers may report the same issue. Never sum their task counts."""
    if not records:
        return "Unresolved"
    if len({(r["status"], r["done"], r["total"]) for r in records}) > 1:
        return "Disputed"
    if any(now - r["published"] > team.STALE for r in records):
        return "Stale"
    item = records[0]
    return f"Reported · {item['status']} · {item['done']}/{item['total']} tasks"


def read(db, key, now, snapshots=(), warnings=(), offset=0):
    require(0 <= offset <= 10**7, "Invalid dependency offset.")
    rows, aliases = index(db)
    require(key in rows, "Unknown issue.")
    edges = rows[key]
    forward, reverse = graph(rows, aliases)
    paths = routes(reverse, key)
    downstream = paths.keys() | {key}
    links, shared = cycle_links(key, forward, reverse)
    links.pop(key, None)
    first_cycle = next((i // LIMIT * LIMIT for i, node in enumerate(paths) if node in links), None)
    remote = defaultdict(list)
    ambiguous_targets = set()
    if not warnings:
        for doc in snapshots:
            for item in doc["issues"]:
                identity, ambiguous = team_view.identity(doc["source"], item)
                if ambiguous:
                    ambiguous_targets.update(edges.keys() & set(item["refs"]))
                elif identity in edges:
                    remote[identity].append(dict(item, published=doc["published"], reporter=doc["owner"]))
    targets = tuple(forward[key])
    local_rows = (
        {
            k: json.loads(body)
            for k, body in db.execute(
                "SELECT feature,body FROM summaries WHERE feature IN ("
                + ",".join("?" for _ in targets)
                + ")",
                targets,
            )
        }
        if targets
        else {}
    )
    statuses = {row["key"]: row["status"] for row in reports.choose(local_rows, False, now)}
    needs = []
    by_local = {}
    for target, condition in edges.items():
        candidates = aliases[target]
        local = None
        if len(candidates) > 1 or (not candidates and target in ambiguous_targets):
            state = "Ambiguous"
        elif candidates:
            local = next(iter(candidates))
            row = local_rows[local]
            status = statuses[local]
            state = "Cycle" if local in downstream else "Local · " + status
            if local not in downstream and remote[target]:
                check = evidence([*remote[target], dict(row, status=status, published=now)], now)
                if check in ("Disputed", "Stale"):
                    state = check
        elif warnings:
            state = "Team evidence unavailable"
        else:
            state = evidence(remote[target], now)
        node = dict(target=target, condition=condition, local=local, state=state)
        if not candidates and target not in ambiguous_targets and remote[target]:
            node["reports"] = len(remote[target])
            node["reporters"] = sorted({r["reporter"] for r in remote[target]})[:3]
            node["published"] = max(r["published"] for r in remote[target])
        if local in by_local:
            first = by_local[local]
            requirements = first.setdefault(
                "requirements", [{"target": first["target"], "condition": first["condition"]}]
            )
            requirements.append({"target": target, "condition": condition})
            if state in ("Disputed", "Stale"):
                # Keep the strongest warning across all references to this issue.
                if first["state"] != "Disputed":
                    first["state"] = state
        else:
            needs.append(node)
            if local is not None:
                by_local[local] = node
        # Ambiguous reports cannot change a unique local identity or its graph.
        if local is not None and target in ambiguous_targets:
            by_local[local].setdefault("ambiguous_refs", []).append(target)
    if scopes := task_context(db, [key], now).get(key):
        for node in needs:
            entries = node.get("requirements", [node])
            node["requirements"] = scoped_requirements(
                ((r["target"], r["condition"]) for r in entries), scopes
            )
    direct = len(reverse[key] - {key})
    page = impact_page(db, paths, shared, links, offset, rows, aliases, now)
    return dict(
        key=key,
        needs=needs,
        blocks=[item["key"] for item in page if item["distance"] == 1],
        count=direct,
        impact=dict(
            total=len(paths),
            direct=direct,
            indirect=len(paths) - direct,
            items=page,
            cycle_members=len(links),
            first_cycle_offset=first_cycle,
        ),
        cyclic=sorted(shared - {key})[:LIMIT],
        offset=offset,
        limit=LIMIT,
    )


def print_tasks(requirement):
    from .display import clock

    for task in requirement.get("tasks", ()):
        status = task["status"]
        if status == "waiting":
            owner = f" on {task['on']}" if task["on"] else ""
            status += owner + " since " + clock(task["since"], "%Y-%m-%d %H:%M:%S")
        print(f"      #{task['id']} {task['name']} · {status}")


def command(
    store,
    key,
    actor,
    user,
    as_json,
    *,
    add,
    remove,
    condition,
    team_folder,
    offset,
    tasks=None,
    set_tasks=None,
    whole_issue=False,
    team_trust=None,
    recipient_key=None,
):
    require(0 <= offset <= 10**7, "Invalid dependency offset.")
    require(not recipient_key or team_trust, "Use --recipient-key with --team-trust.")
    require(not team_trust or team_folder, "Use --team-trust with --team-folder.")
    if add or remove or set_tasks:
        require(not team_folder and not offset, "Read team evidence and pages separately from changes.")
        store.write(
            key,
            "depends",
            actor,
            user=user,
            add=add,
            remove=remove,
            condition=condition,
            tasks=tasks,
            set_tasks=set_tasks,
            whole_issue=whole_issue,
        )
    else:
        require(
            not condition and not tasks and not whole_issue,
            "Use task and condition options with a dependency change.",
        )
    now = store.clock()
    snapshots, warnings = (
        team.Folder(
            team_folder,
            trust=team_trust,
            recipient_key=recipient_key,
            workspace=team_checkpoints.workspace_path(store),
        ).read(now)
        if team_folder
        else ([], [])
    )
    with store.db:
        store.db.execute("BEGIN")
        report = read(store.db, key, now, snapshots, warnings, offset)
    if as_json:
        print(json.dumps(report))
        return
    print("Depends on ·", len(report["needs"]))
    for row in report["needs"]:
        print(" ", row["target"], "·", row["condition"], "·", row["state"], row["local"] or "")
        for i, requirement in enumerate(row.get("requirements", ())):
            if i:
                print("   ", requirement["target"], "·", requirement["condition"])
            print_tasks(requirement)
        for ref in row.get("ambiguous_refs", ()):
            print("    Ambiguous team report ignored ·", ref)
        if row.get("reports"):
            print(
                "   ",
                row["reports"],
                "report ·" if row["reports"] == 1 else "reports ·",
                ", ".join(row["reporters"]),
            )
    impact = report["impact"]
    print(f"Blocks · {impact['direct']} direct · {impact['indirect']} indirect across local projects")
    if impact["cycle_members"]:
        print(
            f"Issues in cycles · {impact['cycle_members']} · First page with a cycle · --offset {impact['first_cycle_offset']}"
        )
    for item in impact["items"]:
        route = "Direct" if item["distance"] == 1 else f"{item['distance']} links via {item['via']}"
        warning = ""
        if via := item["cycle_via"]:
            if via == item["key"]:
                warning = " · Self-reference"
            elif item["cycle"]:
                warning = f" · Cycle with selected issue via {via}"
            else:
                warning = f" · Separate cycle via {via}"
        unit = "task" if item["total"] == 1 else "tasks"
        progress = f"{item['done']} of {item['total']} {unit} done" if item["total"] else "No tasks planned"
        print(f"  {item['key']} · {item['title']} · {item['project']} · {route}{warning} · {progress}")
        for i, condition in enumerate(item["conditions"]):
            print(f"    Needs from {item['via']} · {condition}")
            if "requirements" in item:
                print_tasks(item["requirements"][i])
    if offset + LIMIT < impact["total"]:
        print("More · --offset", offset + LIMIT)
    print("Review each condition separately. Links alone do not prove work is blocked.")
