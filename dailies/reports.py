"""Read models shared by terminal, JSON and future service adapters."""

from collections import defaultdict
from datetime import date, datetime, timedelta
from heapq import nsmallest

from . import roadmap
from .observations import Observations
from .policy import evaluate, fresh
from .tracker import (
    IDLE,
    Feature,
    band,
    flow_eta,
    merged,
    pr_key,
    require,
    session_status,
    step_expiry,
    task_eta,
    web_url,
)


def links(f):
    """Index once for the selected issue. Leave opaque issue keys as plain references."""
    result = defaultdict(dict)
    for ref in f.refs:
        if ref.startswith(("http://", "https://")) and (url := web_url(ref)):
            result[None][url] = dict(url=url, category="link", label="")
    for target, items in f.links.items():
        for item in items:
            result[target][item["url"]] = item
    for pr in f.prs.values():
        if url := web_url(pr["ref"]):
            for target in pr["tasks"]:
                result[target].setdefault(url, dict(url=url, label=pr["ref"], category="pr"))
    return result


def task_clock(task, now):
    # Work sent too late to time has no start or length to show.
    unknown = task.untimed or (task.status == "active" and not task.timed)
    return dict(
        started=None if unknown else task.started,
        origin=task.origin,
        finished=task.since if task.status == "done" and task.timed else None,
        paused_at=task.paused_at,
        seconds=None if unknown else merged(task.intervals(now)),
        expires=task.since + IDLE if task.status == "active" else None,
        waits=[
            dict(w, seconds=None if w.get("untimed") else (w["end"] or now) - w["start"])
            for w in task.waits
        ],
    )


def answered(tasks):
    """List the answers that nobody has acted on yet."""
    return [dict(a.answer, task=a.id, name=a.name) for a in tasks if a.answer]


def outdated(row: dict) -> bool:
    """Tell whether an earlier version stored this summary without a field that readers need.

    The next write replaces a stored summary. Until then it keeps the shape of the version that
    wrote it. Add a check here when overview gains a field that a reader takes for granted.
    """
    gate = row.get("gate")
    return (
        "marks_unknown_times" not in row
        or "requests" not in row
        or any("last" not in step for step in row["steps"])
        or bool(gate and "block_changes" not in gate)
    )


def overview(f, t):
    done, total = f.counts()
    tasks = f.leaves()
    runs = [a for a in tasks if a.status == "active" and not a.stale(t)]
    working = [a.name for a in runs]
    blocked = [a.detail or a.name for a in tasks if a.status in ("waiting", "failed")]
    steps = []
    stale = any(a.stale(t) for a in tasks)
    for lane, flow in f.flows.items():
        a = flow.open(t)
        if a:
            if a["stale"]:
                stale = True
            elif not f.paused:
                working.insert(0, a["name"])
            steps.append(
                {
                    "lane": lane,
                    "expires": step_expiry(a),
                    "last": a["last"],
                    "pos": f"{flow.names.index(a['name']) + 1}/{len(flow.names)}  " if flow.names else "",
                    "name": a["name"],
                    "seconds": a["seconds"],
                    "actor": a["actor"],
                    "user": a.get("user", ""),
                    "stale": a["stale"],
                }
            )
    pending = list(f.outstanding())
    signals = []
    for lane, name, state in pending:
        if state not in ("failed", "stopped"):
            continue
        attempts = [a for a in f.flows[lane].attempts if a["name"] == name]
        count = 0
        for attempt in reversed(attempts):
            if attempt["outcome"] != state:
                break
            count += 1
        reason = lane + "/" + name + " " + state + (f" ×{count}" if count > 1 else "")
        blocked.append(reason)
        signals.append((state, reason, attempts[-1]["end"]))
    untimed = []  # Which signals carry only the time their change arrived.
    for task in tasks:
        if task.status in ("failed", "waiting", "active"):
            reason = f"#{task.id} " + task.name + (" · " + task.detail if task.detail else "")
            if not task.timed:
                untimed.append(len(signals))
            signals.append((task.status, reason, task.since))
    status = (
        "delivered"
        if f.delivery.finished
        else "paused"
        if f.paused
        else "stale"
        if stale
        else "blocked"
        if blocked
        else "active"
        if working
        else "workflow pending"
        if done and done == total and pending
        else "waiting"
        if f.delivery.waiting
        else "delivery pending"
        if f.delivery.stages and done == total
        else "tasks done"
        if done and done == total
        else "ready"
        if total
        else "planning"
    )
    return {
        "key": f.key,
        **({"roadmap": plan} if (plan := roadmap.current(f.events)) else {}),
        "title": f.title,
        "project": f.project,
        "team": f.profile.get("team"),
        "revision": f.profile.get("revision"),
        "profile_digest": f.profile.get("digest"),
        "refs": f.refs,
        "requests": [a.waits[-1] for a in tasks if a.status == "waiting" and a.waits[-1]["on"]],
        **({"answers": answers} if (answers := answered(tasks)) else {}),
        **({"parent": f.parent} if f.parent is not None else {}),
        "users": sorted(f.users),
        "prs": list(f.prs.values()),
        "signals": signals,
        "marks_unknown_times": True,  # Lets outdated() find summaries that predate the marks.
        **({"untimed_signals": untimed} if untimed else {}),
        "delivery": f.delivery.summary(),
        "gate": evaluate(f.profile, f.prs.values(), t),
        "sessions": [
            dict(
                session=s["session"],
                status=session_status(s, t, f.paused),
                actor=s["actor"],
                user=s["user"],
                last=s["last"],
                origin=s.get("origin"),
                reason=s.get("reason"),
            )
            for s in f.sessions.values()
            if s["status"] == "running" or (s["status"] == "handoff" and not s["successor"])
        ],
        "done": done,
        "total": total,
        "left": total - done,
        "status": status,
        "running": [
            dict(
                name=a.name,
                actor=a.actor,
                user=a.user,
                expires=a.since + IDLE,
                **({} if a.timed else {"untimed": True}),
            )
            for a in runs
        ],
        "working": working,
        "blocked": blocked,
        "steps": steps,
        "updated": f.events[-1]["at"],
        **({"last_untimed": True} if "time_unknown" in f.events[-1] else {}),
    }


def daily(f, t, day):
    d = day or date.fromtimestamp(t)
    lower = datetime.combine(d, datetime.min.time()).timestamp()
    upper = datetime.combine(d + timedelta(days=1), datetime.min.time()).timestamp()
    require(lower <= t and f.events[0]["at"] < upper, "No history for this day.")
    before = Feature(e for e in f.events if e["at"] < lower)
    finish = Feature(e for e in f.events if e["at"] < upper)
    origin = {x.id for x in before.leaves()} if before.events else finish.original
    if origin is None:
        origin = {x.id for x in finish.leaves()}
    completed = {x.id for x in before.leaves() if x.status == "done"}
    end = {x.id for x in finish.leaves()}
    now_done = {x.id for x in finish.leaves() if x.status == "done"}
    stop = min(t, upper)
    return {
        "key": f.key,
        "date": str(d),
        "opening": len(origin - completed),
        "added": sorted(end - origin),
        "removed": sorted(origin - end),
        "reopened": sorted((completed - now_done) & end),
        "finished": [{"id": i, "name": finish.tasks[i].name} for i in sorted(now_done - completed)],
        "remaining": len(end - now_done),
        "times": finish.times(stop, lower, detailed=True),
        "history": [e for e in finish.events if e["at"] >= lower],
        "status": overview(finish, stop)["status"],
        "baseline": "midnight" if before.events else "initial plan",
    }


def snapshot(f, mode, t, hist, day=None):
    if mode == "timeline":
        return {"key": f.key, "events": f.events}
    if mode == "today":
        return daily(f, t, day)
    data = overview(f, t)
    if mode == "sessions":
        return {**data, "sessions": list(f.session_report(t))}
    if mode == "delivery":
        return {**data, "stages": f.delivery.report(t), "times": f.times(t, detailed=True)}
    flows = []
    for lane, flow in f.flows.items():
        names = flow.names or list(dict.fromkeys(a["name"] for a in flow.attempts + [flow.current] if a))
        reason, eta = flow_eta(flow, lane, t, hist)
        stages = []
        for n in names:
            a = flow.open(t) if flow.current.get("name") == n else {}
            samples = hist.get((lane, n), [])
            attempts = [b for b in flow.attempts if b["name"] == n]
            stages.append(
                {
                    "name": n,
                    "attempts": len(attempts) + bool(a),
                    "status": ("paused" if f.paused else "stale" if a.get("stale") else "running")
                    if a
                    else flow.status(n),
                    "seconds": sum(b["seconds"] for b in attempts) + a.get("seconds", 0),
                    "samples": len(samples),
                    "range": band(samples),
                }
            )
        flows.append(
            {
                "lane": lane,
                "planned": bool(flow.names),
                "steps": stages,
                "current": flow.open(t),
                "attempts": flow.attempts,
                "eta": None if f.paused else eta,
                "reason": "Paused" if f.paused else reason,
            }
        )
    data.update(flows=flows, times=f.times(t, detailed=True))
    if mode == "activity":
        data["waits"] = sorted(
            (w for a in f.tasks.values() for w in task_clock(a, t)["waits"]), key=lambda w: w["start"]
        )
        observed = Observations(f.events).rows(t)
        if observed:
            data["observations"] = observed
        return data
    reason, eta = task_eta(f, t)
    if data["status"] in ("paused", "blocked", "stale"):
        eta, reason = None, data["status"].title()
    workflow = next(
        (event["workflow_receipt"] for event in reversed(f.events) if event.get("workflow_receipt")), None
    )
    if workflow:
        data["workflow"] = workflow
    attached = links(f)
    data["links"] = list(attached[None].values())
    tasks = {}
    for a in reversed(list(f.tasks.values())):
        kids = [tasks[i] for i in a.children]
        total = sum(k["total"] for k in kids) if kids else int(a.status != "dropped")
        done = sum(k["done"] for k in kids) if kids else int(a.status == "done")
        tasks[a.id] = {
            "id": a.id,
            "name": a.name,
            "parent": a.parent,
            "test": a.test,
            "children": a.children,
            "actor": a.actor,
            "user": a.user,
            "detail": a.detail,
            **({"answer": a.answer} if a.answer else {}),
            "status": "group" if kids else "stale" if a.stale(t) else a.status,
            **task_clock(a, t),
            "links": list(attached[a.id].values()),
            "total": total,
            "done": done,
        }
    start = next((e["at"] for e in f.events if e["kind"] in ("start", "done", "result")), None)
    changes = (
        [(start, 0, len(f.original))] + [c for c in f.changes if c[0] >= start]
        if start is not None
        else f.changes
    )
    data.update(
        tasks=list(reversed(list(tasks.values()))),
        changes=changes,
        recent=f.events[-4:][::-1],
        original=len(f.original) if f.original is not None else None,
        reason=reason,
        eta=eta,
        at=t,
    )
    return data


def identity(e):
    user = e.get("user")
    actor = e.get("actor", "")
    return user + " / " + actor if user and user != actor else actor or user or "—"


def pulls(projects, t, opened=False):
    rows = []
    for project in projects:
        for pr in project["prs"]:
            if opened and pr["status"] in ("merged", "closed"):
                continue
            review = pr["review_seconds"] + (
                max(0, t - pr["review_since"]) if pr["review_since"] is not None else 0
            )
            rows.append(
                {**pr, "key": project["key"], "project": project["project"], "review_seconds": review}
            )
    return sorted(rows, key=lambda p: (p["status"] in ("merged", "closed"), -p["updated"]))


# Stable filter identifiers are independent of board labels. Delivery is
# explicit. Completing planned tasks alone leaves an issue open.
ISSUE_STATES = (
    "planning",
    "ready",
    "active",
    "blocked",
    "waiting",
    "paused",
    "stale",
    "workflow pending",
    "delivery pending",
    "tasks done",
    "delivered",
)
DELIVERY_FILTERS = ("unknown", "pending", "delivered")


def delivery_bucket(row):
    if row["status"] == "delivered":
        return "delivered"
    return "pending" if row.get("delivery", {}).get("total") else "unknown"


STATUS_FILTERS = {
    "open": ISSUE_STATES[:-1],
    "in-progress": ("active", "workflow pending", "delivery pending"),
    "done": ("delivered",),
    **{state.replace(" ", "-"): (state,) for state in ISSUE_STATES},
}


def status_selection(filters):
    require(all(name in STATUS_FILTERS for name in filters), "Unknown issue status.")
    return {state for name in filters for state in STATUS_FILTERS[name]}


def last_change(row: dict) -> float:
    """Return the last substantive event time, in Unix seconds."""
    return row.get("change_at", row["updated"])


def choose(cache, active, t, users=None, *, preserve_order=False, revisions=None):
    rows = []
    for row in cache.values():
        if users and not any(u in row["users"] for u in users):
            continue
        d = row
        if row["status"] != "paused" and (row["running"] or row["steps"]):
            d = dict(row)
            d["running"] = [r for r in row["running"] if r["expires"] >= t]
            d["steps"] = [
                {
                    **r,
                    "stale": t > r["expires"],
                    "seconds": r["seconds"] + max(0, min(t, r["expires"]) - row["updated"]),
                }
                for r in row["steps"]
            ]
            if len(d["running"]) < len(row["running"]) or any(r["stale"] for r in d["steps"]):
                d["status"] = "stale"
            d["working"] = [r["name"] for r in d["steps"] + d["running"] if not r.get("stale")]
        if r_sessions := row["sessions"]:
            d = dict(
                d,
                sessions=[
                    dict(s, status=session_status(s, t, row["status"] == "paused")) for s in r_sessions
                ],
            )
        if d.get("gate") and "expires" in d["gate"]:
            d = dict(d, gate=fresh(d["gate"], t))
        if not active or (
            d["working"]
            and (
                not users
                or any(r.get("user") in users and not r.get("stale") for r in d["steps"] + d["running"])
            )
        ):
            rows.append(d)
    # Match the web sidebar, including events recorded at the same timestamp.
    # Keep updated intact for timer arithmetic and the raw event timestamp in JSON.
    if not preserve_order:
        sort_recent(rows, revisions)
    return rows


def sort_recent(rows, revisions):
    """Order a private list by substantive event time and sequence, newest first."""
    sequences = revisions or {}
    rows.sort(
        key=lambda row: (last_change(row), row.get("change_seq", sequences.get(row["key"], 0))),
        reverse=True,
    )


def idle_due(row, now):
    return now - last_change(row) >= 86400


def focus_candidates(rows, now, limit):
    """Keep all possible actions, but only the oldest visible idle-only issues.

    Portfolio and Briefing pass one summary per issue. Quiet rows can only
    emit an idle alert, so later ones cannot displace the first limit keys.
    """
    idle = []
    for row in rows:
        if (
            row["status"] in ("planning", "ready")
            and not row["prs"]
            and not row["signals"]
            and not row["steps"]
            and not row["sessions"]
            and not row.get("gate")
            and not row["delivery"]["waiting"]
        ):
            if idle_due(row, now):
                idle.append(row)
        else:
            yield row
    yield from nsmallest(limit, idle, key=lambda row: (last_change(row), row["key"]))


def attention_items(rows, t, mine=None, *, include_title: bool = False):
    """Derive actionable observations from the current summaries, including clock-only changes."""
    items = []
    for r in rows:

        def add(kind, text, since, priority=1, *, row=r):
            item = dict(
                key=row["key"],
                project=row["project"],
                kind=kind,
                text=text,
                since=since,
                seconds=max(0, t - since),
                priority=priority,
            )
            if include_title:
                item["title"] = row["title"]
            items.append(item)

        if mine:
            for wait in r.get("requests", []):
                if wait["on"].casefold() == mine.casefold():
                    add(
                        "waiting",
                        f"#{wait['task']} {wait['name']} · {identity(wait)} · {wait['reason']}",
                        wait["start"],
                        0,
                    )
            for answer in r.get("answers", []):
                if mine.casefold() in (answer["asked_by"].casefold(), answer["asked_for"].casefold()):
                    text = f"{answer['by']} answered {answer['asked_by']}: {answer['text']}"
                    add("answered", f"#{answer['task']} {answer['name']} · {text}", answer["at"])
            continue
        delivered = r["status"] == "delivered"
        gate = r.get("gate")
        pending = {pr["ref"] for pr in gate["prs"] if not pr["passed"]} if gate else ()
        for p in r["prs"]:
            status = p["status"]
            if "changes_since" in p and status != "closed":
                status = "changes"
            if delivered:
                # Keep the release receipt. A later review is a separate action.
                if status in ("changes", "review") or p["ref"] in pending:
                    reason = {"changes": "Changes requested", "review": "Review requested"}.get(
                        status, "Checks outstanding"
                    )
                    revision = " @ " + p["head"][:12] if p.get("head") else ""
                    action = " · reopen " + gate["stage"] + " if needed" if gate else ""
                    add(
                        status if status in ("changes", "review") else "checks",
                        f"{pr_key(p['ref'])}{revision} · {reason} · delivered{action}",
                        p.get("changes_since", p["transitions"][-1][0])
                        if status in ("changes", "review")
                        else p["updated"],
                        0,
                    )
                continue
            action = {
                "review": "Review requested",
                "changes": "Changes requested",
                "approved": "Approved · verify merge checks",
            }.get(status)
            if action:
                add(
                    status,
                    pr_key(p["ref"]) + " · " + action,
                    p.get("changes_since", p["transitions"][-1][0]),
                    0 if status == "changes" else 1,
                )
        if delivered or r["status"] == "paused":
            continue
        before = len(items)
        for kind, reason, since in r["signals"]:
            if kind == "active":
                if t > since + IDLE:
                    add("stale", reason, since)
            else:
                add(kind, reason, since, 0)
        for step in r["steps"]:
            if t > step["expires"]:
                add("stale", step["lane"] + "/" + step["name"], step.get("last", step["expires"] - IDLE))
        for s in r["sessions"]:
            if s["status"] == "handoff":
                add("handoff", s["session"] + " · " + s["reason"], s["last"])
            elif t > s["last"] + IDLE:
                add("stale", identity(s) + " · session " + s["session"], s["last"])
        delivery = r["delivery"]
        if gate and gate.get("hold") and not delivery["finished"]:
            add("policy", gate["hold"], last_change(r), 0)
        elif gate and not gate["passed"] and (delivery["next"] == gate["stage"] or gate["prs"]):
            add("checks", "Review incomplete · dailies gate " + r["key"], last_change(r), 0)
        if delivery["waiting"]:
            wait = delivery["waiting"]
            add("waiting", delivery["next"] + " · " + wait["reason"], wait["at"])
        elif r["status"] == "delivery pending" and len(items) == before:
            add("next", "Confirm " + delivery["next"] + " when verified", delivery["since"], 2)
        elif len(items) == before and r["status"] not in ("tasks done", "active") and idle_due(r, t):
            add("idle", r["title"] + " · no substantive change in 24h", last_change(r), 2)
    return sorted(items, key=lambda item: (item["priority"], item["since"], item["key"]))
