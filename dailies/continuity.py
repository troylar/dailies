"""Local decisions derived from recorded work, without changing the tracker."""

import os
import textwrap

from .reports import attention_items, identity
from .tracker import is_routine


def visible(sample=False):
    """Keep demos stable and allow the earlier compact issue view."""
    return os.environ.get("DAILIES_CONTINUITY", "0" if sample else "1") == "1"


def handoff_enabled():
    return os.environ.get("DAILIES_CONTINUITY") == "1"


def inbox(summary, viewer):
    requests = [r for r in summary.get("requests", []) if r["on"].casefold() == viewer.casefold()]
    if not requests:
        return {}
    first = min(requests, key=lambda r: r["start"])
    task = f"#{first['task']} {first['name']}"
    sender = identity(first)
    return dict(
        count=len(requests),
        oldest=first["start"],
        task=task,
        sender=sender,
        reason=first["reason"],
        text=f"{task} · {sender} · {first['reason']}",
    )


def evidence(feature):
    """Only report observed outcomes. A later note or a completed task proves no checks."""
    for e in reversed(feature.events):
        kind = e["kind"]
        if kind == "result":
            subject = f"Test #{e['id']} · {feature.tasks[e['id']].name}"
        elif kind == "end":
            subject = f"{e['lane']} / {e['name']}"
        elif kind == "review":
            subject = f"{e['ref']} · {e['check']} @ {e['head'][:12]}"
        else:
            continue
        return dict(
            kind=kind,
            subject=subject,
            outcome=e["outcome"],
            at=e["at"],
            by=identity(e),
            origin=e.get("origin"),
            head=e.get("head"),
        )
    return None


def next_action(feature, data, direct, now):
    if direct:
        return "Waiting on you", direct["text"]
    if data["status"] == "paused":
        return "Paused", "Confirm ownership and scope before resuming"
    items = attention_items([data], now)
    answers = data.get("answers")
    # An answer lets one task go on. It never hides a problem elsewhere in the issue.
    if answers and not any(item["kind"] in ("failed", "stopped", "policy", "changes") for item in items):
        first = min(answers, key=lambda answer: answer["at"])
        return "Answered", f"#{first['task']} {first['name']} · {first['by']}: {first['text']}"
    for item in items:
        if item["kind"] != "idle":
            labels = {
                "stale": "Confirm before resuming",
                "failed": "Investigate failure",
                "stopped": "Check interrupted work",
                "waiting": "Waiting for a response",
                "handoff": "Review handoff",
                "next": "Next delivery step",
                "policy": "Resolve policy hold",
            }
            return labels.get(item["kind"], "Review pull request"), item["text"]
    if data["delivery"]["finished"]:
        return "Delivered", "Review the recorded delivery receipt"
    if data["working"]:
        return "In progress", data["working"][0]
    for task in data["tasks"]:
        if task["status"] == "todo":
            return "Next task", f"#{task['id']} · {task['name']}"
    for lane, name, _ in feature.outstanding():
        return "Workflow pending", f"{lane} / {name}"
    for pr in data["prs"]:
        if pr["status"] not in ("closed", "merged"):
            return "Check pull request", f"{pr['ref']} · {pr['status']}"
    if not data["total"]:
        return "Planning", "Define the first task or record a planning session"
    return "Tasks complete", "Confirm delivery and record any remaining checks"


def summary(feature, data, viewer, now):
    direct = inbox(data, viewer)
    label, action = next_action(feature, data, direct, now)
    changed = next(e for e in reversed(feature.events) if not is_routine(e))
    # Keep a partial update separate from evidence, including a prior failed result.
    partial = None
    if changed.get("partial_check") and not changed.get("withdrawn"):
        partial = textwrap.shorten(f"#{changed['id']} · {changed['detail']}", width=180, placeholder="…")
    original = data["original"]
    return dict(
        label=label,
        action=action,
        inbox=direct,
        evidence=evidence(feature),
        partial=partial,
        changed=changed["at"],
        by=identity(changed),
        origin=changed.get("origin"),
        scope_delta=None if original is None else data["total"] - original,
        heads=[dict(ref=p["ref"], head=p["head"]) for p in data["prs"] if p.get("head")],
    )
