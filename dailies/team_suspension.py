"""Apply a trusted disabled epoch to one configured local publisher while offline."""

import json
from contextlib import closing
from pathlib import Path

from . import policy, team, team_batches, vault
from .storage import Store
from .tracker import Error, require

SCHEMA = "dailies.team-suspension.v1"
CHANGED = "Publisher state changed. Review the stream and preview the suspension again."
UNKNOWN = "No matching publisher stream. Check the workspace and previous grant."


def _load(file: Path) -> dict:
    try:
        grant = policy.load_yaml(team.read_regular(file, team.MAX_TRUST).decode())
    except (OSError, ValueError, OverflowError):
        raise Error("Check both local grant files. Use readable UTF-8 YAML.") from None
    team_batches.contract(grant)
    return grant


def command(
    path: str, previous: str, grant: str, confirm: str | None, *, before_first_send: bool = False
) -> dict:
    """Confirm a single stream transition. Preserve private events and queued ciphertext."""
    workspace, before, after = (Path(value).expanduser() for value in (path, previous, grant))
    require(not vault.selected(workspace), "Select the publishing workspace.")
    old, new = _load(before), _load(after)
    require(
        old["enabled"] and not new["enabled"] and new["epoch"] > old["epoch"],
        "Select the previous enabled grant and a newer disabled grant.",
    )
    require(
        dict(old, enabled=False, epoch=new["epoch"], expires=new["expires"]) == new,
        "The two grants must identify the same stream, project and participants.",
    )
    scope = team_batches.contract(new)
    prior = (old["epoch"], team.digest(old))
    target = (new["epoch"], team.digest(new))
    with closing(Store(workspace, read_only=confirm is None, existing=True).db) as db, db:
        db.execute("BEGIN" if confirm is None else "BEGIN IMMEDIATE")
        require(
            db.execute("SELECT value FROM metadata WHERE key='source'").fetchone() == (new["source"],),
            UNKNOWN,
        )
        tables = db.execute(
            "SELECT count(*) FROM sqlite_master WHERE type='table' AND name IN ('progress_grants','progress_outbox')"
        ).fetchone()[0]
        require(tables == 2 or (before_first_send and tables == 0), UNKNOWN)
        current, count, head = None, 0, None
        if tables:
            current = db.execute(
                "SELECT epoch,digest FROM progress_grants WHERE scope=?", (scope,)
            ).fetchone()
            count = db.execute("SELECT count(*) FROM progress_outbox WHERE scope=?", (scope,)).fetchone()[0]
            head = db.execute(
                "SELECT position,digest FROM progress_outbox WHERE scope=? ORDER BY position DESC LIMIT 1",
                (scope,),
            ).fetchone()
        if before_first_send:
            require(current in (None, target) and not count, CHANGED)
        else:
            require(current in (prior, target), UNKNOWN)
        # Bind the mode so an unused-stream preview cannot authorize an existing stream.
        context = [SCHEMA, str(workspace.resolve()), prior, target, count, head]
        if before_first_send:
            context.append("before-first-send")
        token = team.digest(context)
        require(confirm is None or token == confirm, CHANGED)
        require(_load(before) == old and _load(after) == new, CHANGED)
        changed = confirm is not None and current != target
        if changed and current is None:
            team_batches.publisher_tables(db)
            db.execute("INSERT INTO progress_grants(scope,epoch,digest) VALUES (?,?,?)", (scope, *target))
        elif changed:
            db.execute("UPDATE progress_grants SET epoch=?,digest=? WHERE scope=?", (*target, scope))
    preview = confirm is None and current != target
    return dict(
        schema=SCHEMA,
        status="preview" if preview else "suspended",
        changed=changed,
        project=new["project"],
        exchange=new["exchange"],
        stream=new["stream"],
        previous_epoch=old["epoch"] if current == prior else None,
        epoch=new["epoch"],
        retained=count,
        confirmation=token if preview else None,
        before_first_send=before_first_send,
    )


def display(result: dict, as_json: bool) -> None:
    if as_json:
        print(json.dumps(result))
        return
    print(
        f"{result['status'].capitalize()} · {result['project']} · {result['exchange']} · {result['stream']}"
    )
    epoch = str(result["epoch"])
    if result["previous_epoch"] is not None:
        epoch = f"{result['previous_epoch']} → {epoch}"
    print(f"Epoch {epoch} · Queued batches retained · {result['retained']}")
    print("This publisher only · Existing folder copies remain")
    if result["before_first_send"] and result["confirmation"]:
        print("No registered stream. Confirm only for a verified unused grant. Keep --before-first-send.")
    if result["confirmation"]:
        print("Review both grants, then repeat with --confirm", result["confirmation"])
