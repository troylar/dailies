"""Private, local reading positions. Never append to the work event stream."""

import json
import os
import sys
import time
from collections import Counter
from contextlib import closing, contextmanager
from hashlib import sha256
from pathlib import Path
from threading import Lock

from . import changelog, preflight, repository_evidence, status_updates
from .publishing import write_snapshot
from .storage import Store
from .tracker import is_routine, require

_lock = Lock()
DEMO_ISSUE = "GH-52"


def digest(*items):
    return sha256(json.dumps(items, sort_keys=True).encode()).hexdigest()


def folder(path, source, viewer, *, area="seen"):
    scope = digest(str(path.resolve()), source, viewer.casefold())
    return Path.home() / ".local" / "state" / "dailies" / area / scope


def version(root):
    try:
        return root.stat().st_mtime_ns
    except OSError:
        return None


def marker(root, key):
    try:
        seq, at, token = json.loads((root / digest(key)).read_text(encoding="ascii"))
        if (
            type(seq) is int
            and 0 < seq < 2**63
            and type(at) in (int, float)
            and 0 < at < 1e11
            and isinstance(token, str)
        ):
            return seq, at, token
    except (OSError, TypeError, ValueError):
        pass
    return None


def changed(root, key, revision):
    if root is None:
        return key == DEMO_ISSUE
    point = marker(root, key)
    return bool(point and point[0] < revision)


def token_for(root, key, seq, event):
    return digest(root.name, key, seq, event)


def matches(db, root, key, seq, token):
    row = db.execute("SELECT event FROM events WHERE feature=? AND seq=?", (key, seq)).fetchone()
    return bool(row and token_for(root, key, seq, json.loads(row[0])) == token)


@contextmanager
def locked_folder(root):
    """Serialize marker comparisons across dashboard processes sharing a profile."""
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    if sys.platform == "win32":
        import msvcrt

        # Lock a stable byte range across processes. Closing releases the lock,
        # even on exceptions. Removing the file would split waiting writers.
        with (root / ".lock").open("a+b") as handle:
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
            yield
        return

    import fcntl

    fd = os.open(root, os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def acknowledge(path, viewer, payload):
    """Only mark the version rendered by the browser, even if newer work has arrived."""
    require(isinstance(payload, dict), "Invalid reading position.")
    key, seq, token = (payload.get(k) for k in ("key", "seq", "token"))
    require(isinstance(key, str) and type(seq) is int and 0 < seq < 2**63, "Invalid issue or position.")
    with _lock, closing(Store(path, read_only=True).db) as db:
        db.execute("BEGIN")
        source = db.execute("SELECT value FROM metadata WHERE key='source'").fetchone()[0]
        root = folder(path, source, viewer)
        require(matches(db, root, key, seq, token), "Issue history changed. Refresh the page.")
        with locked_folder(root):
            previous = marker(root, key)
            if previous and matches(db, root, key, previous[0], previous[2]):
                if previous[0] >= seq or payload.get("first"):
                    return
            write_snapshot(root / digest(key), json.dumps([seq, time.time(), token]))


def summarize(feature, offset, at):
    """Group all visible events. Preserve a recent example per category despite hook noise."""
    counts = Counter()
    examples = {}
    for index in range(len(feature.events) - 1, offset - 1, -1):
        e = feature.events[index]
        kind = e["kind"]
        if is_routine(e):
            continue
        group = {
            "done": "Completed",
            "add": "Added",
            "result": "Test results",
            "wait": "Waits",
            "reopen": "Reopened",
            "drop": "Removed",
            "note": "Notes",
            "pr": "Pull requests",
            "review": "Reviews",
            "stage": "Delivery",
            "link": "Links",
            "session": "Sessions",
            "begin": "Workflow",
            "end": "Workflow",
        }.get(kind, "Other updates")
        if e.get("answer"):
            group = "Answers"
        if kind == "record":
            group = {
                repository_evidence.TOPIC: "Repository updates",
                preflight.TOPIC: "Preflight reports",
                status_updates.TOPIC: "Commits",
            }.get(e.get("topic"), "Observations")
            if group == "Commits" and e["payload"]["kind"] == "status":
                group = "Jira and GitHub changes"
        if e.get("native") or e.get("native_gap"):
            group = "Tool events"
        counts[group] += 1
        if group not in examples:
            item = changelog.web_entry(feature, e, index)
            if kind == "pr":
                item.update(label="Pull request", text=f"{e['ref']} · {e['status']}")
            if group == "Repository updates":
                item.update(label="Repository", text="New PR evidence in Repositories")
            if group == "Preflight reports":
                item.update(label="Preflight", text="New check results in Preflight")
            if kind == "stage":
                item["label"] = "Delivery"
            status_updates.relabel(e, item)
            examples[group] = item
    return dict(
        since=at,
        total=sum(counts.values()),
        counts=counts,
        highlights=sorted(
            examples.values(),
            key=lambda item: (
                item["kind"] == "record",
                item["kind"] not in ("wait", "note", "result"),
            ),
        )[:5],
    )


def details(db, root, feature, now):
    key = feature.key
    if root is None:
        if key != DEMO_ISSUE:
            return None
        at = now - 150 * 60
        offset = sum(e["at"] <= at for e in feature.events)
        return summarize(feature, offset, at)
    seq = db.execute("SELECT revision FROM summaries WHERE feature=?", (key,)).fetchone()[0]
    current = dict(seq=seq, token=token_for(root, key, seq, feature.events[-1]))
    previous = marker(root, key)
    if not previous:
        return dict(current, first=True)
    start, at, token = previous
    if not matches(db, root, key, start, token):
        return dict(current, reset=True)
    if seq == start:
        return dict(current, since=at, total=0)
    count = db.execute("SELECT count(*) FROM events WHERE feature=? AND seq<=?", (key, start))
    offset = count.fetchone()[0]
    return dict(current, **summarize(feature, offset, at))
