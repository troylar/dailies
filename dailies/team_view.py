"""Combine published work without modifying any contributing tracker."""

from collections import defaultdict

from . import roadmap
from .team import STALE
from .tracker import require

PAGE_SIZE = 40


def identity(source, row):
    explicit = [ref for ref in row["refs"] if ref.startswith("dailies:")]
    candidates = explicit or row["refs"]
    if len(candidates) == 1:
        return candidates[0], False
    return source + "/" + row["key"], len(candidates) > 1


def group_issues(snapshots, now):
    groups = defaultdict(list)
    for snapshot in snapshots:
        source = snapshot["source"]
        mapping = {row["key"]: identity(source, row) for row in snapshot["issues"]}
        for row in snapshot["issues"]:
            key, ambiguous = mapping[row["key"]]
            groups[key].append(
                dict(
                    row,
                    owner=snapshot["owner"],
                    source=source,
                    published=snapshot["published"],
                    revision=snapshot["revision"],
                    stale=now - snapshot["published"] > STALE,
                    ambiguous=ambiguous,
                    parent=mapping[row["parent"]][0] if row["parent"] else None,
                )
            )
    nodes = {}
    for key, records in groups.items():
        records.sort(key=lambda r: (r["updated"], r["source"], r["key"]), reverse=True)
        parents = {r["parent"] for r in records if r["parent"]}
        counts = {(r["done"], r["total"]) for r in records}
        issues = []
        if len(parents) > 1:
            issues.append("Different parents")
        if len(counts) > 1:
            issues.append("Progress differs")
        if any(r["ambiguous"] for r in records):
            issues.append("Multiple references")
        if len({r["status"] for r in records}) > 1:
            issues.append("Status differs")
        done, total = counts.pop() if len(counts) == 1 else (0, 0)
        nodes[key] = dict(
            id=key,
            title=records[0]["title"],
            records=records,
            parent=next(iter(parents)) if len(parents) == 1 else None,
            roadmap=roadmap.consensus(records, issues),
            problems=issues,
            done=done,
            total=total,
            children=[],
            disputed=int("Progress differs" in issues),
        )
    return nodes


def forest(nodes, sort="title"):
    """Merged source trees can introduce cycles. Keep all disputed edges visible for review."""
    visited = set()
    for key in nodes:
        trail = {}
        current = key
        while current and current not in visited:
            if current in trail:
                for member in list(trail)[trail[current] :]:
                    nodes[member]["parent"] = None
                    nodes[member]["problems"].append("Circular parent links")
                break
            trail[current] = len(trail)
            current = nodes[current]["parent"]
        visited.update(trail)
    roots = []

    def position(key):
        if sort == "title":
            return nodes[key]["title"].casefold(), key
        return roadmap.order(nodes[key]["roadmap"], sort, key)

    for key in sorted(nodes, key=position):
        parent = nodes[key]["parent"]
        if parent:
            nodes[parent]["children"].append(key)
        else:
            roots.append(key)
    order = []
    stack = [(key, 0) for key in reversed(roots)]
    while stack:
        key, depth = stack.pop()
        nodes[key]["depth"] = depth
        order.append(key)
        stack.extend((child, depth + 1) for child in reversed(nodes[key]["children"]))
    return order


def matches(row, person, project, search):
    return (
        (not person or person == row["owner"])
        and (not project or project == row["project"])
        and (
            not search
            or search
            in " ".join([row["title"], row["key"], row["owner"], row["project"], *row["refs"]]).casefold()
        )
    )


def dashboard(snapshots, warnings, now, params):
    page = int(params.get("page", 0))
    require(0 <= page < 10**7, "Invalid page.")
    person = params.get("person", "")
    project = params.get("project", "")
    search = params.get("q", "").strip().casefold()
    nodes = group_issues(snapshots, now)
    sort = params.get("sort", "title")
    require(sort == "title" or sort in roadmap.SORTS, "Unknown team order.")
    order = forest(nodes, sort)
    projects = set()
    visible = set()
    selected = set()
    totals = dict(done=0, total=0, blocked=0, disputed=0)
    for key in order:
        node = nodes[key]
        records = node["records"]
        projects.update(r["project"] for r in records)
        node["blocked"] = any(r["blockers"] for r in records)
        if any(matches(r, person, project, search) for r in records):
            selected.add(key)
            visible.add(key)
            for field in totals:
                totals[field] += node[field]
        else:
            node.update(done=0, total=0, disputed=0, context=True)
    for key in reversed(order):
        node = nodes[key]
        parent = node["parent"]
        if key in visible and parent:
            visible.add(parent)
            for field in ("done", "total", "disputed"):
                nodes[parent][field] += node[field]
    ordered = [key for key in order if key in visible]
    page = min(page, max(0, (len(ordered) - 1) // PAGE_SIZE))
    start = page * PAGE_SIZE
    unassigned = sum(not nodes[k]["parent"] and not nodes[k]["children"] for k in selected)
    items = []
    for key in ordered[start : start + PAGE_SIZE]:
        item = nodes[key]
        item["childCount"] = len(item.pop("children"))
        item["parentTitle"] = nodes[item["parent"]]["title"] if item["parent"] else None
        items.append(item)
    sources = [
        dict(
            owner=s["owner"],
            source=s["source"],
            published=s["published"],
            revision=s["revision"],
            stale=now - s["published"] > STALE,
            count=len(s["issues"]),
        )
        for s in sorted(snapshots, key=lambda s: (s["owner"], s["source"]))
    ]
    return dict(
        sources=sources,
        warnings=warnings,
        projects=sorted(projects),
        items=items,
        totals=totals,
        count=len(selected),
        page=page,
        more=start + PAGE_SIZE < len(ordered),
        unassigned=unassigned,
    )
