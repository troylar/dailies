"""Explicit, read-only issue plan projections for a dedicated recipient stream."""

import json
import time
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from . import dependencies, handoff, privacy, sharing, team, team_grants, team_progress
from .storage import Store
from .tracker import require

SCHEMA = "dailies.team-plan.v1"
INVALID = "Invalid shared task plan."
SCOPE = "Prepare a dedicated grant with --plan-issue for this issue."


def validate(plan: dict, event: dict, grant: dict) -> None:
    """Check the complete allowlist before queuing and after decryption."""
    from .team_batches import positive

    require(
        isinstance(plan, dict)
        and set(plan) == {"pin", "title", "tasks", "requirements"}
        and event["key"] == grant["plan_issue"]
        and isinstance(plan["pin"], str)
        and handoff.PIN.fullmatch(plan["pin"])
        and team.label(plan["title"])
        and isinstance(plan["tasks"], list)
        and len(plan["tasks"]) <= 500
        and isinstance(plan["requirements"], list)
        and len(plan["requirements"]) <= 24,
        INVALID,
    )
    seen = set()
    parents = set()
    groups = set()
    done = 0
    for task in plan["tasks"]:
        require(
            isinstance(task, dict)
            and set(task) == {"id", "name", "parent", "status", "test", "milestone"}
            and positive(task["id"])
            and task["id"] not in seen
            and team.label(task["name"])
            and type(task["test"]) is bool
            and (task["milestone"] is None or team.label(task["milestone"]))
            and task["status"] in ("group", "todo", "active", "waiting", "done", "failed", "suspended")
            and type(task["parent"]) is int
            and (task["parent"] == 0 or task["parent"] in groups),
            INVALID,
        )
        seen.add(task["id"])
        if task["parent"]:
            parents.add(task["parent"])
        if task["status"] == "group":
            groups.add(task["id"])
        done += task["status"] == "done"
    require(
        parents == groups and (done, len(seen) - len(groups)) == (event["done"], event["total"]), INVALID
    )
    refs = set()
    for edge in plan["requirements"]:
        require(
            isinstance(edge, dict)
            and set(edge) == {"ref", "tasks"}
            and team.label(edge["ref"])
            and edge["ref"] not in refs
            and isinstance(edge["tasks"], list)
            and len(edge["tasks"]) <= 24
            and all(positive(i) and i in seen and i not in groups for i in edge["tasks"])
            and len(set(edge["tasks"])) == len(edge["tasks"]),
            INVALID,
        )
        refs.add(edge["ref"])
    privacy.screen(plan, "shared plan")
    require(len(team.encoded(plan)) <= 128 * 1024, "Plan exceeds 128 KiB.")


def review(store: Store, grant: dict) -> dict:
    """Caller holds a snapshot. Bind approval to both the recipient and the reviewed content."""
    from .team_batches import observations

    require("plan_issue" in grant, SCOPE)
    key = grant["plan_issue"]
    (event,) = observations(store.db, grant["project"], [key])
    issue = store.read(key)
    snapshot = handoff.preview_issue(store, issue)
    draft = snapshot["draft"]
    events = issue.events
    bindings = dependencies.bindings(events)
    # Parents precede children. Keep only branches with an in-scope leaf.
    # Do not rewrite the local handoff or silently drop a stale dependency.
    included = set()
    for task in reversed(draft["tasks"]):
        if task["status"] != "group" or task["id"] in included:
            included.update((task["id"], task["parent"]))
    plan = dict(
        pin=snapshot["pin"],
        title=draft["title"],
        tasks=[task for task in draft["tasks"] if task["id"] in included],
        requirements=[
            dict(ref=ref, tasks=bindings.get(ref, [])) for ref in sorted(dependencies.current(events))
        ],
    )
    validate(plan, event, grant)
    privacy.screen(event, "progress observations")
    return dict(
        schema=SCHEMA,
        status="preview",
        event=event,
        plan=plan,
        recipient=grant["recipient"],
        confirm=team.digest([grant, event, plan]),
    )


def preview(path: str, grant: str) -> dict:
    from .team_batches import contract

    file = Path(grant).expanduser()
    raw, local = team_grants.load_grant(file)
    contract(local)
    with closing((store := Store(path, read_only=True)).db) as db, db:
        db.execute("BEGIN")
        sharing.permit(store)
        require(
            db.execute("SELECT value FROM metadata WHERE key='source'").fetchone() == (local["source"],),
            "Grant belongs to a different publisher.",
        )
        result = review(store, local)
        require(
            local["enabled"] and local["expires"] > time.time() and team_grants.read_grant(file) == raw,
            "Check the current enabled plan grant.",
        )
        return result


def snapshot(db, grant: dict, recipient: str) -> dict:
    from .team_batches import validate as validate_batch

    require(isinstance(grant, dict) and "plan_issue" in grant, SCOPE)
    stream = team_progress.read_stream(db, grant, recipient, SCHEMA)
    if isinstance(stream, dict):
        return stream
    if stream.status != "current" or not stream.cursor:
        return dict(schema=SCHEMA, status="empty" if stream.status == "current" else stream.status)
    row = db.execute(
        "SELECT body,digest FROM progress_batches WHERE scope=? AND position=?",
        (stream.scope, stream.cursor),
    ).fetchone()
    require(row and row[0], team_progress.RECONCILE)
    doc = json.loads(row[0])
    require(team.digest(doc) == row[1] and doc["revision"] == stream.cursor, team_progress.RECONCILE)
    validate_batch(doc, grant)
    return dict(
        schema=SCHEMA,
        status="received",
        position=stream.cursor,
        epoch=grant["epoch"],
        event=doc["events"][0],
        plan=doc["plan"],
    )


def command(path: str, operation: str, grant: str, recipient_key: str | None) -> dict:
    if operation == "preview":
        require(not recipient_key, "Use --recipient-key only for show.")
        return preview(path, grant)
    require(recipient_key, "Use --recipient-key for show.")
    return team_progress.receiver(path, grant, recipient_key, snapshot)


def display(result: dict, as_json: bool) -> None:
    if as_json:
        print(json.dumps(result))
        return
    if "plan" not in result:
        print(result["status"].capitalize(), "· Plan withheld")
        return
    plan, event = result["plan"], result["event"]
    print(result["status"].capitalize(), "·", event["project"], "·", event["key"], "·", plan["title"])
    print(plan["pin"])
    print(
        "Issue update",
        datetime.fromtimestamp(int(event["at"]), timezone.utc).isoformat(),
        "· Event",
        event["seq"],
    )
    print(f"{event['done']}/{event['total']} tasks · Delivery unknown")
    for task in plan["tasks"]:
        print(
            f"  #{task['id']} · {task['status']} · {task['name']}",
            "· Test" if task["test"] else "",
            f"· Under #{task['parent']}" if task["parent"] else "",
            f"· {task['milestone']}" if task["milestone"] else "",
        )
    for edge in plan["requirements"]:
        print("Requires", edge["ref"], "·", ", ".join(f"#{i}" for i in edge["tasks"]) or "Whole issue")
    if "confirm" in result:
        print("Recipient", result["recipient"])
        print("Review before sending · --plan", result["confirm"])
    else:
        print(f"Epoch {result['epoch']} · Batch {result['position']} · Read only")
