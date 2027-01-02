"""The journal entry: the one shape for everything that happened in a server project.

Task and issue changes stay history events and are shown in this shape. Everything else is written as an
entry. What is not known is None and is never guessed.
"""

import json
import re
from datetime import datetime, timezone

from .. import privacy, status_updates
from ..tracker import require
from . import sqlite_people

FIELDS = (
    "kind",
    "kind_version",
    "sentence",
    "result",
    "actor",
    "for",
    "issue",
    "task",
    "worktree",
    "branch",
    "started",
    "finished",
    "source",
    "source_id",
    "basis",
    "evidence",
    "corrects",
    "run",
    "data",
    "sent_from",
)
KINDS = (
    "task.started",
    "test.started",
    "test.finished",
    "ci.finished",
    "commit",
    "question",
    "answer",
    "correction",
    "review",
    "assigned",
    "worktree.tied",
    "file.added",
    "steps.set",
    "step.moved",
    "promise.proposed",
    "promise.made",
    "promise.confirmed",
    "promise.changed",
    "promise.withdrawn",
)
TEAM = re.compile(r"team\.[a-z][a-z0-9-]{0,39}")
RESULTS = ("passed", "failed", "done", "cancelled", "unknown", None)
BASES = ("measured", "ci", "stated")
ACTORS = ("person", "agent", "ci", "server")
# Who did it, who for, when it arrived, what it is and how we know are never corrected.
CORRECTABLE = {"result", "sentence", "started", "finished", "issue", "task", "data"}
SENTENCE = 200
DATA_BYTES = 4096


def moment(value: object, name: str) -> str | None:
    if value is None:
        return None
    try:
        found = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (AttributeError, ValueError):
        found = None
    require(found, f"Give {name} as an ISO time.")
    require(found.tzinfo, f"Give {name} with its time zone.")
    return status_updates.utc(found.astimezone(timezone.utc).timestamp())


def _line(value: object, name: str, most: int = SENTENCE) -> str | None:
    # A person's mark stands for their address, and counts as one character.
    said = sqlite_people.MARK.sub("@", value) if isinstance(value, str) else None
    require(
        value is None or said is not None and 0 < len(said) <= most and said.isprintable(),
        f"Send {name} as one line of up to {most} characters.",
    )
    return value


def checked(given: dict) -> dict:
    """Return a complete entry from what a writer sent, or refuse it."""
    require(given.keys() <= set(FIELDS), "Unknown field in a journal entry.")
    entry = {name: given.get(name) for name in FIELDS}
    kind = entry["kind"]
    require(isinstance(kind, str) and (kind in KINDS or TEAM.fullmatch(kind)), "Unknown kind of entry.")
    entry["kind_version"] = 1 if entry["kind_version"] is None else entry["kind_version"]
    require(type(entry["kind_version"]) is int and entry["kind_version"] > 0, "Unknown kind version.")
    require(_line(entry["sentence"], "sentence"), "Say what happened in one sentence.")
    require(entry["result"] in RESULTS, "Unknown result.")
    require(entry["basis"] in BASES, "Say how this is known: measured, ci or stated.")
    actor = entry["actor"]
    require(isinstance(actor, dict) and actor.get("type") in ACTORS, "Say who or what did this.")
    for name in ("source", "source_id", "branch", "corrects", "run"):
        _line(entry[name], name)
    require(entry["source"], "Say where this came from.")
    require(type(entry["task"]) in (int, type(None)), "Send task as a number.")
    for name in ("started", "finished"):
        entry[name] = moment(entry[name], name)
    entry["data"] = {} if entry["data"] is None else entry["data"]
    require(isinstance(entry["data"], dict), "Send data as an object.")
    size = len(json.dumps(entry["data"], allow_nan=False).encode())
    require(size <= DATA_BYTES, f"Keep data within {DATA_BYTES} bytes.")
    require((kind == "correction") == bool(entry["corrects"]), "A correction names the entry it corrects.")
    if kind == "correction":
        changes = entry["data"].get("set")
        require(
            isinstance(changes, dict) and changes and changes.keys() <= CORRECTABLE,
            "A correction may change only " + ", ".join(sorted(CORRECTABLE)) + ".",
        )
        require(changes.get("result") in RESULTS, "Unknown result.")
    privacy.screen(entry, "journal entry")
    return entry


UNKNOWN_START = "sent late, time unknown"
NEVER_HEARD = "never reported back"
# The kinds whose own start or end says when they happened. Others happened when the server got them.
OWN_TIME = {
    "test.started": "started",
    "test.finished": "finished",
    "ci.finished": "finished",
    "step.moved": "started",
}


def happened(entry: dict) -> tuple[str | None, str | None]:
    """Return when an entry took place, or why that is not known. It is worked out, never stored."""
    if name := OWN_TIME.get(entry["kind"]):
        if entry[name] is None:
            return None, NEVER_HEARD if entry["source"] == "server" else UNKNOWN_START
        return entry[name], None
    return entry["finished"] or entry["started"] or entry["received"], None


def _short(text: str) -> str:
    text = " ".join("".join(c if c.isprintable() else " " for c in text).split())
    return text if len(text) <= SENTENCE else text[: SENTENCE - 1] + "…"


def _change(event: dict, task: str) -> tuple[str, str | None, str]:
    """Return the kind, result and sentence of a change to a task's state."""
    actor, state, detail = event["actor"], event["state"], event.get("detail", "")
    tested = event.get("kind") == "result"
    if event.get("kind") == "reopen":
        return "task.reopened", None, f"{actor} reopened “{task}”"
    if event.get("answer"):
        return "answer", None, f"{event.get('user') or actor}: {detail}"
    if state == "waiting":
        if on := event.get("on"):
            return "question", None, f"{actor} asks {on}: {detail}"
        return "task.waiting", None, f"{actor} is waiting on “{task}”: {detail}"
    if state == "active":
        return "task.started", None, f"{actor} started “{task}”"
    if state in ("done", "failed") and tested:
        result = "passed" if state == "done" else "failed"
        return "test.finished", result, f"“{task}” {result}"
    if state == "done":
        return "task.done", "done", f"{actor} finished “{task}”"
    if state == "failed":
        return "task.failed", "failed", f"“{task}” failed: {detail}"
    if state == "dropped":
        return "task.dropped", "cancelled", f"{actor} dropped “{task}”: {detail}"
    return "task.paused", None, f"{actor} paused “{task}”"


def from_event(feature, event: dict, issue: dict, earlier: list[dict]) -> dict:
    """Show one history event as an entry. `earlier` holds the issue's events before it."""
    known = "entry" in event  # History from before entry IDs does not say how it was made.
    key_id = event.get("key_id")
    task = event.get("id") if "state" in event or event["kind"] == "add" else None
    name = feature.tasks[task].name if task in feature.tasks else ""
    payload = event.get("payload") or {}
    result, data, source_id, basis = None, {}, None, "stated" if known else None
    source = ("assistant" if key_id else "person") if known else None
    if "state" in event:
        kind, result, sentence = _change(event, name)
        if kind == "answer":
            asked = (e for e in reversed(earlier) if e.get("id") == task and e.get("state") == "waiting")
            data = dict(question=next(asked, {}).get("entry"))
        elif kind == "question":
            data = dict(to=event.get("on_id"))
    elif event["kind"] == "add":
        kind, sentence = "task.added", f"{event['actor']} added “{name}”"
    elif event["kind"] == "plan":
        kind, sentence = "issue.created", f"{event['actor']} created “{event['title']}”"
    elif payload:
        kind, sentence = payload.get("kind", "update"), event.get("detail") or "Update"
        data = dict(payload.get("data") or {})
        if kind == "commit" and known:
            source, source_id, basis = "hook", data.get("commit"), "measured"
    else:
        kind = "link.added" if event["kind"] == "link" else event["kind"]
        sentence = event.get("detail") or f"{event['actor']}: {kind}"
    at = status_updates.utc(event["at"])
    taken = None
    if "time_unknown" not in event:
        taken = status_updates.utc(event.get("happened_at", event["at"]))
    when = taken if "state" in event else None
    return {
        "entry": event.get("entry"),
        "kind": kind,
        "kind_version": 1,
        "sentence": _short(sentence),
        "result": result,
        "actor": dict(
            type=("agent" if key_id else "person") if known else None, name=event["actor"], key_id=key_id
        ),
        "for": dict(id=event.get("user_id"), email=event.get("user") or None),
        "issue": issue,
        "task": task,
        "worktree": None,
        "branch": None,
        "started": when if event.get("state") == "active" else None,
        "finished": when if event.get("state") in ("done", "failed", "dropped") else None,
        "received": at,
        "source": source,
        "source_id": source_id,
        "basis": basis,
        "evidence": payload.get("evidence"),
        "corrects": None,
        "run": None,
        "data": data,
        "sent_from": event.get("sent_from"),
        "happened": taken,
        "happened_unknown": None if taken else UNKNOWN_START,
    }
