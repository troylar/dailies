"""Reach within one bounded selection. Edges express requirements, never acceptance."""

from . import dependencies


def rank(graph: dict[str, set[str]], groups: list[dict] | None = None) -> dict:
    """Count each dependent once, including through diamonds. Exclude self from reach."""
    reverse = {key: set() for key in graph}
    for issue, needs in graph.items():
        for prerequisite in needs:
            reverse[prerequisite].add(issue)
    descendants = {key: dependencies.reachable(reverse, key) for key in graph}
    cycles = sorted(key for key, needs in graph.items() if needs & descendants[key])
    rows = []
    for key, direct in reverse.items():
        affected = descendants[key] - {key}
        if affected:
            rows.append(dict(key=key, direct=sorted(direct - {key}), affected=sorted(affected)))
    for number, group in enumerate(groups or [], 1):
        direct = {entry["local"] for entry in group["requirements"]}
        affected = set().union(*(descendants[key] for key in direct))
        rows.append(
            dict(group=number, status=group["status"], direct=sorted(direct), affected=sorted(affected))
        )
    rows.sort(
        key=lambda row: (-len(row["affected"]), "group" in row, row.get("key", ""), row.get("group", 0))
    )
    return dict(ranking=rows, cycles=cycles)


def team(result: dict) -> dict:
    """Follow only selected local edges. Publisher reports carry no dependency graph."""
    graph = {key: set() for key in result["selected"]}
    excluded = 0
    for entry in result["separate"]:
        target = entry["target"].removeprefix(dependencies.LOCAL)
        if entry["status"] == "local" and target in graph:
            graph[entry["local"]].add(target)
        else:
            excluded += 1
    return dict(rank(graph, result["groups"]), excluded=excluded)


def compact(impact: dict) -> dict:
    """Return counts only, omitting local and publisher references."""
    return dict(
        prerequisites=len(impact["ranking"]),
        most_affected=max((len(row["affected"]) for row in impact["ranking"]), default=0),
        cycle_members=len(impact["cycles"]),
        excluded=impact["excluded"],
    )


def display(impact: dict, groups: list[dict] | None = None) -> None:
    print("Dependency impact · Selected links only")
    if "prerequisites" in impact:
        print(
            f"Prerequisites {impact['prerequisites']} · Largest reach {impact['most_affected']} · Issues in cycles {impact['cycle_members']}"
        )
    else:
        if impact["cycles"]:
            print("Review dependency cycles ·", ", ".join(impact["cycles"]))
        for row in impact["ranking"]:
            if "group" in row:
                group = groups[row["group"] - 1]
                ref = min(entry["target"] for entry in group["requirements"])
                label = f"Group {row['group']} · {ref} · {row['status']}"
            else:
                label = row["key"]
            direct, total = len(row["direct"]), len(row["affected"])
            print(f"{label} · {total} affected · {direct} direct · {total - direct} indirect")
            print("  ", ", ".join(row["affected"]))
        if not impact["ranking"]:
            print("No linked prerequisites in this selection.")
    if "excluded" in impact:
        print(f"Excluded requirements {impact['excluded']} · Publisher dependency paths unknown")
    print("Check conditions before treating these links as blockers.")
