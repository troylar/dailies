"""Read a bounded set of private conditions against one reconciled publisher stream."""

import json
import time
from collections import defaultdict
from datetime import datetime, timezone

from . import dependencies, team, team_matches, team_progress
from .tracker import require

SCHEMA = "dailies.team-overview.v1"
LIMIT = 50


def requirements(db, selected: list[str]) -> tuple[dict, list[str]]:
    """Seek the latest dependency revision once per selected issue in one statement."""
    rows = db.execute(
        """SELECT k.value, (
                  SELECT json_extract(event,'$.kind')='plan' AND json_extract(event,'$.key')=k.value
                  FROM events WHERE feature=k.value ORDER BY seq LIMIT 1),
                  e.seq,e.event FROM json_each(?) k
           LEFT JOIN events e ON e.seq=(
               SELECT seq FROM events INDEXED BY dependency_events WHERE feature=k.value
               AND json_extract(event,'$.dependency')=1 ORDER BY seq DESC LIMIT 1)""",
        (json.dumps(selected),),
    )
    slots = {}
    empty = []
    for local, known, seq, raw in rows:
        require(known, "Unknown local issue or missing plan. Check the selected keys and receiving vault.")
        edges = json.loads(raw)["payload"] if raw else {}
        require(len(edges) <= dependencies.LIMIT, team_progress.RECONCILE)
        if not edges:
            empty.append(local)
        revision = team.digest([seq, raw])
        for target, condition in sorted(edges.items()):
            slots[team.digest([local, target])] = (
                revision,
                dict(local=local, target=target, condition=condition),
            )
    return slots, empty


def selections(db, scope: str, identity: str, slots: dict) -> dict:
    if not team_matches.exists(db):
        return {}
    rows = db.execute(
        """SELECT m.slot,m.issue,m.revision,m.proof FROM json_each(?) k
           CROSS JOIN progress_matches m ON m.scope=? AND m.grant_hash=? AND m.slot=k.value""",
        (json.dumps(list(slots)), scope, identity),
    )
    matches = {}
    for slot, key, revision, proof in rows:
        require(proof == team.digest([[scope, identity, slot], revision, key]), "Saved match inconsistent.")
        matches[slot] = (key, revision)
    return matches


def _group(slots, matches):
    grouped = defaultdict(list)
    targets = defaultdict(set)
    separate = []
    for slot, (revision, entry) in slots.items():
        target = entry["target"]
        if target.startswith(dependencies.LOCAL):
            separate.append(dict(entry, status="local"))
        elif slot not in matches:
            separate.append(dict(entry, status="unmatched"))
        else:
            key, saved = matches[slot]
            if revision != saved:
                separate.append(dict(entry, status="review"))
            else:
                targets[target].add(key)
                grouped[key].append(entry)
    disputed = {key for keys in targets.values() if len(keys) > 1 for key in keys}
    return grouped, disputed, separate


def observations(
    db, state: team_progress.Stream, grant: dict, keys: set[str], *, now: float | None = None
) -> dict:
    """Read accepted event bodies only. Skip keys involved in competing mappings."""
    rows = db.execute(
        """SELECT k.value,e.seq,e.body FROM json_each(?) k
           LEFT JOIN progress_events e ON e.scope=? AND e.seq=(
               SELECT seq FROM progress_events INDEXED BY progress_by_issue
               WHERE scope=? AND json_extract(body,'$.key')=k.value AND position<=?
               ORDER BY seq DESC LIMIT 1)""",
        (json.dumps(sorted(keys)), state.scope, state.scope, state.cursor),
    )
    now = time.time() if now is None else now
    return {
        key: team_progress.observation(grant, key, seq, raw, now) if raw else dict(status="missing")
        for key, seq, raw in rows
    }


def command(path, local_keys: list[str], grant: str, recipient_key: str) -> dict:
    """Only include fresh, distinct upstream task counts. Never infer local acceptance."""
    selected = list(dict.fromkeys(local_keys))
    require(0 < len(selected) <= LIMIT, "Select 1 to 50 distinct local issues.")

    def inspect(db, authority, recipient):
        state = team_progress.read_stream(db, authority, recipient, SCHEMA)
        if isinstance(state, dict):
            return state
        if state.status != "current":
            return dict(schema=SCHEMA, status=state.status, batch=state.dispute or state.cursor + 1)
        team_progress.require_dependency_indexes(db)
        slots, empty = requirements(db, selected)
        identity = team.digest(authority)
        grouped, disputed, separate = _group(slots, selections(db, state.scope, identity, slots))
        reports = observations(db, state, authority, grouped.keys() - disputed)
        groups = []
        done = total = fresh = 0
        for key, entries in sorted(grouped.items()):
            report = reports.get(key, dict(status="disputed"))
            groups.append(dict(key=key, requirements=entries, **report))
            if report["status"] == "reported":
                fresh += 1
                done += report["observation"]["done"]
                total += report["observation"]["total"]
        return dict(
            schema=SCHEMA,
            status="current",
            project=authority["project"],
            stream=authority["stream"],
            grant=identity,
            epoch=authority["epoch"],
            cursor=state.cursor,
            selected=selected,
            empty=empty,
            separate=separate,
            groups=groups,
            counts=dict(
                selected=len(selected),
                requirements=len(slots),
                upstream=len(groups),
                fresh=fresh,
                done=done,
                total=total,
                left=total - done,
            ),
        )

    return team_progress.receiver(path, grant, recipient_key, inspect)


def show_condition(entry: dict) -> None:
    print("  ", entry["local"], "·", entry["condition"])
    print("    ", entry["target"])


def display(result: dict, as_json: bool) -> None:
    if as_json or "groups" not in result:
        team_progress.display(result, as_json)
        return
    counts = result["counts"]
    print(
        f"{result['project']} · Local issues {counts['selected']} · Requirements {counts['requirements']}"
    )
    print(f"Upstream issues with fresh counts · {counts['fresh']} of {counts['upstream']}")
    if counts["total"]:
        print(f"Fresh reports · {counts['done']}/{counts['total']} tasks complete · {counts['left']} left")
    print("Delivery unknown · Review each condition separately")
    for group in result["groups"]:
        print(group["key"], "·", group["status"].capitalize())
        if report := group.get("observation"):
            stamp = datetime.fromtimestamp(report["at"], timezone.utc).isoformat()
            print(
                "  ",
                f"{report['done']}/{report['total']} tasks" if report["total"] else "No planned tasks",
                "·",
                stamp,
            )
        for entry in group["requirements"]:
            show_condition(entry)
    show_separate(result, "No match on this stream")


def show_separate(result: dict, unmatched: str) -> None:
    for entry in result["separate"]:
        print(
            {
                "local": "Local dependency",
                "unmatched": unmatched,
                "review": "Confirm match again",
            }[entry["status"]]
        )
        show_condition(entry)
    for key in result["empty"]:
        print(key, "· No dependencies")
