"""Personal sidebar priorities stored separately from issue history."""

import json
from contextlib import closing

from .publishing import write_snapshot
from .seen import folder, locked_folder
from .storage import Store
from .tracker import require

STATES = ("pinned", "deprioritized")


def read(root):
    try:
        content = json.loads((root / "issues.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    require(
        isinstance(content, dict) and all(value in STATES for value in content.values()),
        "Invalid sidebar priorities.",
    )
    return content


def save(path, viewer, payload):
    require(isinstance(payload, dict), "Expected an issue and sidebar priority.")
    key, state = payload.get("key"), payload.get("priority")
    require(isinstance(key, str) and state in (*STATES, "normal"), "Invalid sidebar priority.")
    with closing(Store(path, read_only=True).db) as db:
        source = db.execute("SELECT value FROM metadata WHERE key='source'").fetchone()[0]
        require(
            db.execute("SELECT 1 FROM summaries WHERE feature=?", (key,)).fetchone(),
            "The issue no longer exists.",
        )
    root = folder(path, source, viewer, area="priorities")
    with locked_folder(root):
        items = read(root)
        if state == "normal":
            items.pop(key, None)
        else:
            items[key] = state
        write_snapshot(root / "issues.json", json.dumps(items, sort_keys=True))
