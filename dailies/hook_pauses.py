"""Operator holds for existing named subscriptions, independent of global publication."""

import json
import uuid

from . import privacy, sharing
from .display import clock
from .tracker import require


def ensure_table(db) -> None:
    db.execute("""CREATE TABLE IF NOT EXISTS hook_pauses(
        id TEXT PRIMARY KEY, name TEXT NOT NULL, opened REAL NOT NULL,
        reporter TEXT NOT NULL, closed REAL, reviewer TEXT)""")
    db.execute("CREATE INDEX IF NOT EXISTS hook_pauses_by_name ON hook_pauses(name)")
    db.execute("CREATE INDEX IF NOT EXISTS hook_pauses_open ON hook_pauses(name) WHERE closed IS NULL")


def _available(db):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='hook_pauses'").fetchone()


def permit(db, name: str, generation: int | None = None) -> int:
    """Return a generation that changes even for a pause released between polls."""
    current = 0
    if _available(db):
        active, current = db.execute(
            """SELECT EXISTS(SELECT 1 FROM hook_pauses WHERE name=? AND closed IS NULL),
                coalesce((SELECT max(rowid) FROM hook_pauses WHERE name=?),0)""",
            (name, name),
        ).fetchone()
        require(not active, "Hook paused. Review dailies sharing status --hook NAME.")
    require(generation is None or generation == current, "Hook settings changed. Restart after review.")
    return current


def command(store, name: str, actor: str, operation: str, reference: str | None, as_json: bool) -> None:
    """Record or inspect a hold without touching the cursor or issue history."""
    privacy.screen(name, "hook name")
    db = store.db
    change = operation in ("pause", "resume")
    with db:
        db.execute("BEGIN IMMEDIATE" if change else "BEGIN")
        require(
            db.execute("SELECT 1 FROM hook_cursors WHERE name=?", (name,)).fetchone(),
            "Unknown hook. Check the subscription name.",
        )
        if change:
            require(not store.workspace, "Protected workspaces already disable publication.")
            require(not store.binding, "Manage publication outside an assistant session.")
            privacy.screen(actor, "sharing operator")
            ensure_table(db)
            if operation == "pause":
                reference = uuid.uuid4().hex
                db.execute(
                    "INSERT INTO hook_pauses VALUES (?,?,?,?,NULL,NULL)",
                    (reference, name, store.clock(), actor),
                )
            else:
                result = db.execute(
                    "UPDATE hook_pauses SET closed=?, reviewer=? WHERE id=? AND name=? AND closed IS NULL",
                    (store.clock(), actor, reference, name),
                )
                require(
                    result.rowcount == 1,
                    "Unknown or released hook pause. Check sharing status --hook NAME.",
                )
        workspace, _ = sharing.state(db)
        pauses = []
        if _available(db):
            pauses = [
                dict(id=uid, opened=opened, reporter=reporter, closed=closed, reviewer=reviewer)
                for uid, opened, reporter, closed, reviewer in db.execute(
                    """SELECT id,opened,reporter,closed,reviewer FROM hook_pauses
                       WHERE name=? AND (? OR closed IS NULL) ORDER BY rowid DESC""",
                    (name, operation == "history"),
                )
            ]
    count = sum(p["closed"] is None for p in pauses)
    status = "disabled" if store.workspace else "paused" if count or workspace else "available"
    if as_json:
        print(
            json.dumps(
                dict(
                    schema="dailies.hook-pauses.v1",
                    hook=name,
                    publication=status,
                    active=count,
                    workspace_pauses=workspace,
                    reference=reference,
                    pauses=pauses,
                )
            )
        )
        return
    print(f"Hook {name} · {status} · {count} hook pauses · {workspace} workspace pauses")
    for p in pauses:
        print(p["id"], clock(p["opened"], "%Y-%m-%d %H:%M:%S"), "·", p["reporter"])
        if p["closed"] is not None:
            print("  Released", clock(p["closed"], "%Y-%m-%d %H:%M:%S"), "·", p["reviewer"])
