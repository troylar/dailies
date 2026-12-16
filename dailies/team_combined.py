"""Group only explicit receiver choices within one grant set and one read transaction."""

import time
from collections import Counter, defaultdict
from datetime import datetime, timezone

from . import dependencies, dependency_impact, team, team_batches, team_overview, team_progress
from .tracker import require

SCHEMA = "dailies.team-combined.v1"
MAX_STREAMS = 16


def _components(edges):
    """A target may name several publishers. A publisher issue can have several aliases."""
    reverse = defaultdict(set)
    for target, identities in edges.items():
        for identity in identities:
            reverse[identity].add(target)
    remaining = set(edges)
    for first in sorted(edges):
        if first not in remaining:
            continue
        pending = {first}
        targets = set()
        identities = set()
        while pending:
            target = pending.pop()
            remaining.remove(target)
            targets.add(target)
            for identity in edges[target] - identities:
                identities.add(identity)
                pending.update(reverse[identity] - targets)
        yield sorted(targets), sorted(identities)


def _reconcile(identities, reports, ambiguous_sources):
    """Only unanimous, fresh task counts can contribute. Timestamps never break ties."""
    sources = {source for source, _, _ in identities}
    numbers = {
        (item["observation"]["done"], item["observation"]["total"])
        for item in reports
        if "observation" in item
    }
    if sources & ambiguous_sources or len(sources) != len(identities):
        return dict(status="disputed", reason="identity")
    if len(numbers) > 1:
        return dict(status="disputed", reason="counts")
    for status in ("missing", "future", "stale", "unplanned"):
        if any(item["status"] == status for item in reports):
            return dict(status=status)
    ((done, total),) = numbers
    return dict(status="reported", done=done, total=total)


def _links(db, streams, slots):
    """Resolve selected aliases. Never let an old choice silently rejoin a revised plan."""
    by_slot = defaultdict(list)
    for grant, state in streams:
        matches = team_overview.selections(db, state.scope, team.digest(grant), slots)
        for slot, (key, revision) in matches.items():
            by_slot[slot].append((grant, key, revision))
    separate = []
    # Keep conditions per local requirement but read each selected observation only once.
    conditions = defaultdict(list)
    edges = defaultdict(set)
    wanted = defaultdict(set)
    for slot, (revision, entry) in slots.items():
        target = entry["target"]
        choices = by_slot[slot]
        if target.startswith(dependencies.LOCAL):
            separate.append(dict(entry, status="local"))
        elif not choices:
            separate.append(dict(entry, status="unmatched"))
        else:
            current = [(g, k) for g, k, saved in choices if saved == revision]
            review = [g["stream"] for g, _, saved in choices if saved != revision]
            if not current:
                separate.append(dict(entry, status="review", review_streams=review))
                continue
            conditions[target].append(dict(entry, review_streams=review))
            for grant, key in current:
                edges[target].add((grant["source"], grant["project"], key))
                wanted[grant["stream"]].add(key)
    return conditions, edges, wanted, separate


def _evidence(db, streams, wanted):
    now = time.time()
    evidence = defaultdict(list)
    provenance = []
    signers = defaultdict(set)
    for grant, state in streams:
        stream = grant["stream"]
        signers[grant["source"]].add(grant["public_key"])
        provenance.append(
            dict(
                stream=stream,
                source=grant["source"],
                project=grant["project"],
                epoch=grant["epoch"],
                grant=team.digest(grant),
                cursor=state.cursor,
            )
        )
        for key, report in team_overview.observations(db, state, grant, wanted[stream], now=now).items():
            identity = (grant["source"], grant["project"], key)
            evidence[identity].append(dict(stream=stream, project=grant["project"], key=key, **report))
    ambiguous_sources = {source for source, keys in signers.items() if len(keys) > 1}
    return evidence, provenance, ambiguous_sources


def _combine(db, selected, streams):
    team_progress.require_dependency_indexes(db)
    slots, empty = team_overview.requirements(db, selected)
    conditions, edges, wanted, separate = _links(db, streams, slots)
    evidence, provenance, ambiguous_sources = _evidence(db, streams, wanted)
    groups = []
    done = total = fresh = 0
    for targets, identities in _components(edges):
        reports = [report for identity in identities for report in evidence[identity]]
        summary = _reconcile(identities, reports, ambiguous_sources)
        requirements = [entry for target in targets for entry in conditions[target]]
        if summary["status"] == "reported" and any(entry["review_streams"] for entry in requirements):
            summary = dict(status="review")
        groups.append(dict(requirements=requirements, reports=reports, **summary))
        if summary["status"] == "reported":
            fresh += 1
            done += summary["done"]
            total += summary["total"]
    return dict(
        schema=SCHEMA,
        status="current",
        exchange=streams[0][0]["exchange"],
        streams=provenance,
        selected=selected,
        groups=groups,
        separate=separate,
        empty=empty,
        counts=dict(
            selected=len(selected),
            requirements=len(slots),
            groups=len(groups),
            fresh=fresh,
            done=done,
            total=total,
            left=total - done,
        ),
    )


def command(
    path,
    local_keys: list[str],
    grants: list[str],
    recipient_key: str,
    *,
    dashboard: str | None = None,
    revision: int | None = None,
    user: str | None = None,
) -> dict:
    """Inspect an explicit exchange selection. No implicit healthy subset on failure."""
    require(2 <= len(grants) <= MAX_STREAMS, "Select 2 to 16 distinct publisher streams.")

    def inspect(db, authorities, recipient):
        selected, metadata = team_overview.selection(db, local_keys, dashboard, revision, user)
        scopes = {team_batches.contract(grant) for grant in authorities}
        require(len(scopes) == len(authorities), "Select each publisher stream only once.")
        require(len({g["exchange"] for g in authorities}) == 1, "Choose grants for one exchange.")
        streams = []
        for grant in sorted(authorities, key=lambda g: g["stream"]):
            state = team_progress.read_stream(db, grant, recipient, SCHEMA)
            if isinstance(state, dict):
                return dict(state, stream=grant["stream"])
            if state.status != "current":
                return dict(
                    schema=SCHEMA,
                    status=state.status,
                    stream=grant["stream"],
                    batch=state.dispute or state.cursor + 1,
                )
            streams.append((grant, state))
        return _combine(db, selected, streams) | metadata

    return team_progress.with_grants(path, grants, recipient_key, inspect)


def compact(result: dict) -> dict:
    """Keep decisions and exception counts without sending detailed evidence to an assistant."""
    return dict(
        schema=SCHEMA,
        status="current",
        summary=True,
        **({"impact": dependency_impact.compact(result["impact"])} if "impact" in result else {}),
        **({"dashboard": {"revision": result["dashboard"]["revision"]}} if "dashboard" in result else {}),
        counts=result["counts"],
        streams=len(result["streams"]),
        empty=len(result["empty"]),
        group_status=dict(Counter(g["status"] for g in result["groups"])),
        separate_status=dict(Counter(e["status"] for e in result["separate"])),
        pending_reviews=sum(len(e.get("review_streams", [])) for e in result["separate"])
        + sum(len(e["review_streams"]) for g in result["groups"] for e in g["requirements"]),
    )


def display(result: dict, as_json: bool, *, summary: bool = False) -> None:
    if summary and "groups" in result:
        result = compact(result)

    if as_json or "counts" not in result:
        team_progress.display(result, as_json)
        if not as_json:
            print("Check stream", result["stream"])
        return
    team_overview.show_dashboard(result)
    counts = result["counts"]
    heading = (
        f"Streams {result['streams']}"
        if summary
        else f"{result['exchange']} · Streams {len(result['streams'])}"
    )
    print(f"{heading} · Local issues {counts['selected']} · Requirements {counts['requirements']}")
    print(f"Fresh upstream groups · {counts['fresh']} of {counts['groups']}")
    if counts["total"]:
        print(f"Fresh reports · {counts['done']}/{counts['total']} tasks complete · {counts['left']} left")
    print("Delivery unknown · Review each condition separately")
    if "impact" in result:
        dependency_impact.display(result["impact"], result.get("groups"))
    if summary:
        for label, field in (
            ("Upstream groups", "group_status"),
            ("Separate requirements", "separate_status"),
        ):
            if result[field]:
                print(label, "·", " · ".join(f"{k} {v}" for k, v in sorted(result[field].items())))
        print(
            f"Matches to review {result['pending_reviews']} · Issues without dependencies {result['empty']}"
        )
        return
    for group in result["groups"]:
        print(group["status"].capitalize(), "· Reports", len(group["reports"]))
        if reason := group.get("reason"):
            print(
                "Check the saved mappings and publisher identities."
                if reason == "identity"
                else "Ask the publishers to reconcile their counts."
            )
        for report in group["reports"]:
            print("  ", report["project"], "·", report["key"], "·", report["status"])
            print("    ", report["stream"])
            if obs := report.get("observation"):
                print(
                    "    ",
                    f"{obs['done']}/{obs['total']} tasks",
                    "·",
                    datetime.fromtimestamp(obs["at"], timezone.utc).isoformat(),
                )
        for entry in group["requirements"]:
            team_overview.show_condition(entry)
            for stream in entry["review_streams"]:
                print("     Confirm again ·", stream)
    team_overview.show_separate(result, "No match on selected streams")
