"""Workspace-local publication interlock, separate from work and retention state."""

import json
import uuid

from . import privacy, rollouts
from .display import clock
from .tracker import require

PAUSED = "Publication paused. Check dailies sharing status before restarting publishers."
CHANGED = "Publication settings changed. Restart the publisher after review."


def ensure_table(db):
    db.execute("""CREATE TABLE IF NOT EXISTS sharing_pauses(
        id TEXT PRIMARY KEY, reason TEXT NOT NULL, opened REAL NOT NULL,
        reporter TEXT NOT NULL, closed REAL, reviewer TEXT)""")
    db.execute("CREATE INDEX IF NOT EXISTS open_sharing_pauses ON sharing_pauses(id) WHERE closed IS NULL")


def available(db):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='sharing_pauses'").fetchone()


def state(db):
    if not available(db):
        return 0, 0
    return db.execute("""SELECT (SELECT count(*) FROM sharing_pauses WHERE closed IS NULL),
        (SELECT coalesce(max(rowid),0) FROM sharing_pauses)""").fetchone()


def permit(store, generation=None):
    """A pause and release between two polls must still stop an existing worker."""
    count, current = state(store.db)
    require(not store.workspace and not count, PAUSED)
    require(generation is None or generation == current, CHANGED)
    return current


def pause(store, reason, actor):
    ensure_table(store.db)
    uid = uuid.uuid4().hex
    store.db.execute(
        "INSERT INTO sharing_pauses(id,reason,opened,reporter) VALUES(?,?,?,?)",
        (uid, reason, store.clock(), actor),
    )
    return uid


def pending_projects(db):
    """Only the latest rollout matters, even when an older recovered entry remains."""
    return [
        project
        for (project,) in db.execute("SELECT DISTINCT project FROM policy_rollouts ORDER BY project")
        if rollouts.current(db, project).get("recovered")
    ]


def command(store, actor, operation, reference, as_json, *, hook=None):
    db = store.db
    change = operation in ("pause", "resume")
    require((operation == "resume") == bool(reference), "Supply one pause ID only with sharing resume.")
    if hook:
        from . import hook_pauses

        return hook_pauses.command(store, hook, actor, operation, reference, as_json)
    with db:
        db.execute("BEGIN IMMEDIATE" if change else "BEGIN")
        if change:
            require(not store.workspace, "Protected workspaces already disable publication.")
            require(not store.binding, "Manage publication outside an assistant session.")
            privacy.screen(actor, "sharing operator")
            if operation == "pause":
                reference = pause(store, "incident", actor)
            else:
                ensure_table(db)
                restore = db.execute(
                    "SELECT 1 FROM sharing_pauses WHERE id=? AND reason='restore' AND closed IS NULL",
                    (reference,),
                ).fetchone()
                require(
                    not restore or not pending_projects(db),
                    "Confirm all recovered project policies with --checkpoint. Check dailies sharing status.",
                )
                result = db.execute(
                    "UPDATE sharing_pauses SET closed=?,reviewer=? WHERE id=? AND closed IS NULL",
                    (store.clock(), actor, reference),
                )
                require(
                    result.rowcount == 1, "Unknown or already released pause. Check dailies sharing status."
                )
        count, _ = state(db)
        records = []
        if available(db):
            where = "" if operation == "history" else "WHERE closed IS NULL"
            records = [
                dict(
                    id=uid,
                    reason=reason,
                    opened=opened,
                    reporter=reporter,
                    closed=closed,
                    reviewer=reviewer,
                )
                for uid, reason, opened, reporter, closed, reviewer in db.execute(
                    f"SELECT id,reason,opened,reporter,closed,reviewer FROM sharing_pauses {where} ORDER BY rowid DESC"
                )
            ]
        pending = (
            pending_projects(db)
            if any(r["reason"] == "restore" and r["closed"] is None for r in records)
            else []
        )
    status = "disabled" if store.workspace else "paused" if count else "available"
    if as_json:
        print(
            json.dumps(
                dict(
                    publication=status,
                    active=count,
                    reference=reference,
                    pauses=records,
                    pending_projects=pending,
                )
            )
        )
        return
    print(f"Publication {status} · {count} active")
    for project in pending:
        print(f"  Confirm policy with --checkpoint · {project}")
    for item in records:
        start = clock(item["opened"], "%Y-%m-%d %H:%M:%S")
        print(f"{item['id']}  {item['reason']} · {start} · {item['reporter']}")
        if item["closed"] is not None:
            print("  Released", clock(item["closed"], "%Y-%m-%d %H:%M:%S"), "·", item["reviewer"])
