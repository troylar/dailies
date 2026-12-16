"""Private operator selections in a receiving vault. Never store counts or key paths."""

import json

from . import team, team_progress
from .team_batches import contract
from .tracker import require

SCHEMA = "dailies.team-match.v1"
MISSING = "No saved match for this grant and requirement. Confirm the pair before saving."
DIFFERENT = "A different issue is saved. Forget the exact old pair first."


def exists(db) -> bool:
    return bool(
        db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='progress_matches'").fetchone()
    )


def clear(db, scope: str | None = None) -> None:
    """Never carry operator decisions into another epoch or a restored receiver."""
    if exists(db):
        if scope is None:
            db.execute("DELETE FROM progress_matches")
        else:
            db.execute("DELETE FROM progress_matches WHERE scope=?", (scope,))


def command(
    path,
    operation: str,
    local: str,
    reference: str,
    grant: str,
    recipient_key: str,
    stream: str | None = None,
    issue: str | None = None,
) -> dict:
    require(operation in ("save", "show", "forget"), "Choose save, show or forget.")
    target = team.reference(reference)
    require(target, "Use a qualified dependency reference.")

    def apply(db, authority: dict, recipient: str) -> dict:
        scope = contract(authority)
        require(authority["recipient"] == recipient, "Select the granted recipient key.")
        if operation != "show":
            require(stream == authority["stream"], "Select the expected publisher stream.")
        slot = (scope, team.digest(authority), team.digest([local, target]))
        saved = (
            db.execute(
                "SELECT issue,revision,proof FROM progress_matches WHERE scope=? AND grant_hash=? AND slot=?",
                slot,
            ).fetchone()
            if exists(db)
            else None
        )
        if operation == "forget":
            require(saved and saved[0] == issue, "Select the exact saved match to forget.")
            db.execute("DELETE FROM progress_matches WHERE scope=? AND grant_hash=? AND slot=?", slot)
            return dict(schema=SCHEMA, status="forgotten")
        if operation == "show":
            require(saved, MISSING)
        selected = saved[0] if operation == "show" else issue
        review = dict(schema=SCHEMA, status="review", stream=authority["stream"], key=selected)
        if operation == "show":
            require(saved[2] == team.digest([slot, saved[1], selected]), "Saved match inconsistent.")
        try:
            result = team_progress.snapshot(
                db, authority, recipient, dependency=[local, target, authority["stream"], selected]
            )
        except team_progress.MissingRequirement:
            if operation != "show":
                raise
            return review
        if "condition" not in result:
            require(operation == "show", "Progress withheld. Check the grant and stream before saving.")
            return dict(result, schema=SCHEMA)
        _, recorded = team_progress.requirement(db, local, target)
        if operation == "show":
            if saved[1] != recorded:
                return review
        else:
            require("observation" in result, "Receive the selected issue before saving a match.")
            require(not saved or saved[0] == issue, DIFFERENT)
            db.execute("""CREATE TABLE IF NOT EXISTS progress_matches(
                scope TEXT, grant_hash TEXT, slot TEXT, issue TEXT, revision TEXT, proof TEXT,
                PRIMARY KEY(scope,grant_hash,slot))""")
            row = (issue, recorded, team.digest([slot, recorded, selected]))
            if saved != row:
                db.execute("INSERT OR REPLACE INTO progress_matches VALUES(?,?,?,?,?,?)", (*slot, *row))
        return dict(result, schema=SCHEMA, association="saved", operation=operation)

    return team_progress.receiver(path, grant, recipient_key, apply, write=operation != "show")


def display(result: dict, as_json: bool) -> None:
    if as_json:
        print(json.dumps(result))
    elif result["status"] == "review":
        print("Review saved match ·", result["stream"], "·", result["key"])
        print("Dependencies changed. Confirm again or forget this exact pair.")
    elif result["status"] == "forgotten":
        print("Match forgotten · Received progress unchanged")
    else:
        if "condition" in result:
            print("Match saved" if result["operation"] == "save" else "Saved match")
        team_progress.display(result, False)
