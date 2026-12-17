"""Explicit, read-only issue plan projections for a dedicated recipient stream."""

import json
import time
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from . import (
    dependencies,
    handoff,
    privacy,
    sharing,
    team,
    team_blocks,
    team_compare,
    team_grants,
    team_progress,
)
from .storage import Store
from .tracker import Error, require

PICKUP = "dailies.team-plan-pickup.v1"
COMPARISON = "dailies.team-plan-comparison.v1"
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
        team_blocks.permit(db, local["recipient"])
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


def snapshot(db, grant: dict, recipient: str, *, expected=None) -> dict:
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
    if expected is not None:
        team_compare.require_match(db, grant, stream, expected)
    return dict(
        schema=SCHEMA,
        status="received",
        position=stream.cursor,
        epoch=grant["epoch"],
        event=doc["events"][0],
        plan=doc["plan"],
    )


def changes(before: dict, after: dict) -> dict:
    """Compare stable IDs. Do not reproduce earlier titles, names, pins or references."""
    old = {t["id"]: t for t in before["tasks"]}
    new = {t["id"]: t for t in after["tasks"]}
    items = []
    for key in sorted(old.keys() | new.keys()):
        if key not in old:
            items.append(dict(id=key, change="added", status=new[key]["status"]))
        elif key not in new:
            items.append(dict(id=key, change="removed"))
        elif old[key] != new[key]:
            fields = sorted(k for k in old[key] if old[key][k] != new[key][k])
            item = dict(id=key, change="updated", fields=fields)
            if "status" in fields:
                item.update(previous=old[key]["status"], status=new[key]["status"])
            items.append(item)
    prior = {e["ref"]: set(e["tasks"]) for e in before["requirements"]}
    current = {e["ref"]: set(e["tasks"]) for e in after["requirements"]}
    requirements = dict(
        added=len(current.keys() - prior.keys()),
        removed=len(prior.keys() - current.keys()),
        reassigned=sum(prior[k] != current[k] for k in prior.keys() & current.keys()),
    )
    affected = set()
    whole_issue = False
    for ref in prior.keys() | current.keys():
        if prior.get(ref) != current.get(ref):
            for selections in (prior, current):
                if ref in selections:
                    affected.update(selections[ref])
                    whole_issue |= not selections[ref]
    return dict(
        affected_tasks=sorted(affected),
        whole_issue=whole_issue,
        items=items,
        requirements=requirements,
        title_changed=before["title"] != after["title"],
        pin_changed=before["pin"] != after["pin"],
    )


def compare(db, grant, recipient, baseline: Path) -> dict:
    from . import team_batches

    latest = snapshot(db, grant, recipient[2])
    if "plan" not in latest:
        return dict(schema=COMPARISON, status=latest["status"])
    try:
        raw = team.read_regular(baseline, team_batches.MAX_BATCH)
    except OSError:
        raise Error("Cannot read the selected baseline. Choose an available encrypted batch.") from None
    previous = team_batches.open_batch(raw, grant, recipient)
    position = previous["revision"]
    accepted = db.execute(
        "SELECT digest FROM progress_batches WHERE scope=? AND position=?",
        (team_batches.contract(grant), position),
    ).fetchone()
    require(
        position <= latest["position"] and accepted == (team.digest(previous),),
        "Choose a matching batch already accepted in this stream.",
    )
    event = latest["event"]
    return dict(
        schema=COMPARISON,
        status="compared",
        baseline=position,
        position=latest["position"],
        epoch=latest["epoch"],
        done=event["done"],
        total=event["total"],
        delivery="unknown",
        **changes(previous["plan"], latest["plan"]),
    )


def pickup(view: dict, expect_pin: str | None) -> dict:
    """Reduce a validated receiver snapshot before the final grant and expiry checks."""
    if view["status"] != "received":
        return dict(schema=PICKUP, status=view["status"])
    plan, event = view["plan"], view["event"]
    require(
        expect_pin is None or plan["pin"] == expect_pin,
        "Plan pin mismatch. Confirm the current plan with the sender before continuing.",
    )
    groups, items = handoff.pickup_tasks(plan["tasks"])
    remaining = {task["id"] for task in items}
    requirements = []
    for edge in plan["requirements"]:
        ids = [i for i in edge["tasks"] if i in remaining]
        # Never turn an edge on finished tasks into a whole-issue requirement.
        if not edge["tasks"] or ids:
            requirements.append(dict(ref=edge["ref"], tasks=ids))
    return dict(
        schema=PICKUP,
        status="received",
        epoch=view["epoch"],
        position=view["position"],
        pin=plan["pin"],
        pin_checked=expect_pin is not None,
        project=event["project"],
        key=event["key"],
        title=plan["title"],
        at=event["at"],
        done=event["done"],
        total=event["total"],
        remaining=len(items),
        delivery="unknown",
        items=items,
        groups=groups,
        requirements=requirements,
    )


def command(
    path: str,
    operation: str,
    grant: str,
    recipient_key: str | None,
    baseline=None,
    expect_pin=None,
    expect_stream=None,
) -> dict:
    require(expect_stream is None or operation == "pickup", "Use --expect-stream only with pickup.")
    expected = team_compare.parse_expected("receiver", expect_stream)
    require(
        expect_pin is None or (operation == "pickup" and handoff.PIN.fullmatch(expect_pin)),
        "Use --expect-pin only with pickup and a complete plan pin.",
    )
    require(
        (operation == "compare") == bool(baseline),
        "Use --baseline only with compare, where it is required.",
    )
    if operation == "preview":
        require(not recipient_key, "Use --recipient-key only for show, compare and pickup.")
        return preview(path, grant)
    require(recipient_key, "Use --recipient-key for show, compare and pickup.")
    if operation == "pickup":

        def inspect(db, local, key):
            result = pickup(snapshot(db, local, key, expected=expected), expect_pin)
            if expected is not None and result["status"] == "received":
                result["stream_checked"] = True
            return result

        return team_progress.receiver(path, grant, recipient_key, inspect)
    if operation == "compare":
        file = Path(baseline).expanduser()
        for private in (path, grant, recipient_key):
            team.outside_shared(
                Path(private).expanduser(), file.parent, "Keep receiver state outside the batch folder."
            )
        return team_progress.with_recipient(
            path, [grant], recipient_key, lambda db, grants, key: compare(db, grants[0], key, file)
        )
    return team_progress.receiver(path, grant, recipient_key, snapshot)


def display_changes(result: dict) -> None:
    print(f"Batch {result['baseline']} → {result['position']} · Epoch {result['epoch']} · Read only")
    print(f"{result['done']}/{result['total']} tasks · Delivery unknown")
    if result["title_changed"]:
        print("Issue title changed")
    for item in result["items"]:
        detail = ", ".join(item.get("fields", []))
        if "previous" in item:
            detail = detail.replace("status", f"{item['previous']} → {item['status']}")
        print(" · ".join(filter(None, [f"#{item['id']}", item["change"], detail or item.get("status")])))
    totals = result["requirements"]
    if any(totals.values()):
        print("Requirements ·", " · ".join(f"{n} {k}" for k, n in totals.items()))
        scope = ["Whole issue"] if result["whole_issue"] else []
        scope.extend(f"#{key}" for key in result["affected_tasks"])
        print("Review dependency scope ·", ", ".join(scope))
    elif not result["items"] and not result["title_changed"]:
        print("No visible plan changes")
    if result["pin_changed"]:
        print("Plan pin changed · Confirm the current plan before continuing")


def print_task(task, *, grouped=False):
    status = "" if grouped else f"{task['status']} · "
    print(
        f"  #{task['id']} · {status}{task['name']}",
        "· Test" if task["test"] else "",
        f"· Under #{task['parent']}" if task["parent"] else "",
        f"· {task['milestone']}" if task["milestone"] else "",
    )


def display_requirements(requirements):
    for edge in requirements:
        print("Requires", edge["ref"], "·", ", ".join(f"#{i}" for i in edge["tasks"]) or "Whole issue")


def display_pickup(result):
    print("Received snapshot", result["project"], result["key"], result["title"], sep=" · ")
    print(f"Epoch {result['epoch']} · Batch {result['position']} · Read only")
    print("Issue update", datetime.fromtimestamp(int(result["at"]), timezone.utc).isoformat())
    if result.get("stream_checked"):
        print("Publisher position and history matched")
    print("Pin matched" if result["pin_checked"] else "Confirm pin with sender", result["pin"])
    progress = (
        f"{result['remaining']} left · {result['done']}/{result['total']} tasks done"
        if result["total"]
        else "No tasks planned"
    )
    print(progress, "· Delivery unknown")
    for group in result["groups"]:
        print(
            f"Group #{group['id']} · {group['name']}",
            f"· Under #{group['parent']}" if group["parent"] else "",
        )
    previous = None
    for task in result["items"]:
        if previous != task["status"]:
            previous = task["status"]
            print("To do" if previous == "todo" else previous.capitalize())
        print_task(task, grouped=True)
    if result["requirements"]:
        print("Check requirements · Resolution unknown")
        display_requirements(result["requirements"])


def display(result: dict, as_json: bool) -> None:
    if as_json:
        print(json.dumps(result))
        return
    if result["status"] == "compared":
        display_changes(result)
        return
    if result.get("schema") == PICKUP and result["status"] == "received":
        display_pickup(result)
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
        print_task(task)
    display_requirements(plan["requirements"])
    if "confirm" in result:
        print("Recipient", result["recipient"])
        print("Review before sending · --plan", result["confirm"])
    else:
        print(f"Epoch {result['epoch']} · Batch {result['position']} · Read only")
