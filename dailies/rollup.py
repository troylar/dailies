"""Read-only watch sets. Each issue contributes its current leaves just once."""

import json

from . import reports
from .display import span
from .tracker import require, task_eta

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


def watch(store, keys, now):
    unique = dict.fromkeys(keys)
    require(0 < len(unique) <= LIMIT, "Watch 1–25 different issues.")
    members = []
    estimates = []
    missing = []
    for key in unique:
        feature = store.read(key)
        if not feature.key:
            missing.append(key)
            continue
        row = reports.overview(feature, now)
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
    complete = estimates and len(estimates) == needed and not missing and not result["unplanned"]
    return dict(
        **result,
        members=members,
        missing=missing,
        estimated=len(estimates),
        unfinished=needed,
        serial=[sum(part) for part in zip(*estimates, strict=True)] if complete else None,
        parallel=[max(part) for part in zip(*estimates, strict=True)] if complete else None,
    )


def display(store, keys, as_json):
    store.db.execute("BEGIN")
    group = watch(store, keys, store.clock())
    if as_json:
        print(json.dumps(group))
        return
    done, total = group["done"], group["total"]
    percent = f"{100 * done // total}%" if total else "No tasks"
    print(
        f"{percent} · {done}/{total} tasks · {total - done} left · {group['delivered']}/{group['issues']} delivered"
    )
    if group["serial"]:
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
