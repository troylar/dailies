"""Private directed requirements. Resolve only explicit, qualified identities."""

import json
import sqlite3
from collections import defaultdict
from itertools import islice

from . import reports, team, team_checkpoints, team_view
from .tracker import require

TOPIC = "dailies.dependencies.v1"
LOCAL = "local:"
LIMIT = 24


def current(events):
    for event in reversed(events):
        if event.get("dependency"):
            return event["payload"]
    return {}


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


def impact_page(
    db: sqlite3.Connection,
    paths: dict[str, tuple[int, str]],
    shared: set[str],
    links: dict[str, str],
    offset: int,
    rows: dict,
    aliases: dict,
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
    return [
        dict(
            key=k,
            title=labels[k][0],
            project=labels[k][1],
            distance=paths[k][0],
            via=paths[k][1],
            done=labels[k][2],
            total=labels[k][3],
            conditions=[condition for ref, condition in rows[k].items() if aliases[ref] == {paths[k][1]}],
            cycle=k in shared,
            cycle_via=links.get(k),
        )
        for k in keys
    ]


def revise(db, feature, *, add=None, remove=None, condition=None):
    require(bool(add) != bool(remove), "Choose one dependency change.")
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
    direct = len(reverse[key] - {key})
    page = impact_page(db, paths, shared, links, offset, rows, aliases)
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
    team_trust=None,
    recipient_key=None,
):
    require(0 <= offset <= 10**7, "Invalid dependency offset.")
    require(not recipient_key or team_trust, "Use --recipient-key with --team-trust.")
    require(not team_trust or team_folder, "Use --team-trust with --team-folder.")
    if add or remove:
        require(not team_folder and not offset, "Read team evidence and pages separately from changes.")
        store.write(key, "depends", actor, user=user, add=add, remove=remove, condition=condition)
    else:
        require(not condition, "Use --condition with --add.")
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
        for requirement in row.get("requirements", ())[1:]:
            print("   ", requirement["target"], "·", requirement["condition"])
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
        for condition in item["conditions"]:
            print(f"    Needs from {item['via']} · {condition}")
    if offset + LIMIT < impact["total"]:
        print("More · --offset", offset + LIMIT)
    print("Review each condition separately. Links alone do not prove work is blocked.")
